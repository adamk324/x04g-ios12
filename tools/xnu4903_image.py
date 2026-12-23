#!/usr/bin/env python3
"""Build a QEMU boot image for an XNU 4903 ARM64 Mach-O kernel.

--machine picks the board: raspi3b for BCM2837 kernels, virt for MT8167 ones.

Places the Mach-O segments at a 2 MiB-congruent physical base, builds a
minimal Apple Device Tree (ADT) and an XNU 4903 boot_args, and emits a tiny
stub that enters the kernel with x0 = boot_args.

Usage:
  python xnu4903_image.py --kernel kernel.development.bcm2837 --out out/qemu
"""

import argparse
import os
import struct

MACHO_MAGIC = 0xFEEDFACF
LC_SEGMENT_64 = 0x19
LC_UNIXTHREAD = 0x5
SZ_2M = 0x200000
SZ_16K = 0x4000

MACHINES = {
    # BCM2837 kernel. Peripherals start where RAM ends; the timer and interrupt
    # routing are in the ARM local block.
    "raspi3b": dict(
        ram_base=0, ram_end=0x3F000000, phys_base=0x10000000, stub_pa=0x80000,
        stub="stub.bin", device_type="bcm2837-io", compatible="arm,cortex-a53",
        soc_base=0x3F000000, pic=[(0x40000000, 0x1000)], timer=(0x40000000, 0x1000),
        uart=(0x3F201000, 0x1000), uart_props={},
        qemu="-M raspi3b -cpu cortex-a53 -smp 4 -m 1G -display none -serial file:serial0.txt"),
    # MT8167 kernel. Like the X04G clock: Cortex-A35, GICv2, secure firmware
    # and RAM at 1 GiB. The UART is a 16550 on a PCI card (see stub_virt.S).
    "virt": dict(
        ram_base=0x40000000, ram_end=0x80000000, phys_base=0x50000000, stub_pa=0x40200000,
        stub="stub_virt.bin", device_type="mt8167-io", compatible="arm,cortex-a35",
        soc_base=0x08000000, pic=[(0x08000000, 0x1000), (0x08010000, 0x2000)],
        timer=(0x0A000000, 0x1000),      # must exist in the ADT; never accessed
        uart=(0x3EFF1000, 0x8), uart_props={"reg-shift": 0},
        qemu="-M virt,secure=on,virtualization=on,gic-version=2,highmem=off "
             "-cpu cortex-a35 -smp 4 -m 1G -nic none -display none -serial null "
             "-chardev file,id=s0,path=serial0.txt -device pci-serial,chardev=s0,addr=2"),
}


def parse_macho(path):
    b = open(path, "rb").read()
    magic, _, _, filetype, ncmds, _, _, _ = struct.unpack_from("<IiiIIIII", b, 0)
    if magic != MACHO_MAGIC:
        raise SystemExit(f"{path}: not a 64-bit little-endian Mach-O")
    segs, entry, off = [], None, 32
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", b, off)
        if cmd == LC_SEGMENT_64:
            name = b[off + 8:off + 24].split(b"\0")[0].decode()
            vmaddr, vmsize, fileoff, filesize, _, initprot, _, _ = \
                struct.unpack_from("<QQQQIIII", b, off + 24)
            segs.append(dict(name=name, vmaddr=vmaddr, vmsize=vmsize,
                             fileoff=fileoff, filesize=filesize, initprot=initprot))
        elif cmd == LC_UNIXTHREAD:
            flavor, count = struct.unpack_from("<II", b, off + 8)
            data = off + 16
            # arm_thread_state64: x[29], fp, lr, sp, pc, cpsr
            entry = struct.unpack_from("<Q", b, data + 256)[0]
        off += cmdsize
    if entry is None:
        raise SystemExit("no LC_UNIXTHREAD entry point")
    return b, segs, entry


class Node:
    def __init__(self, name):
        self.props = [("name", name.encode() + b"\0")]
        self.children = []

    def prop(self, name, value):
        self.props.append((name, value))
        return self

    def child(self, node):
        self.children.append(node)
        return node


def u32(*v):
    return struct.pack("<%dI" % len(v), *v)


def u64(*v):
    return struct.pack("<%dQ" % len(v), *v)


def serialize(node):
    out = bytearray(struct.pack("<II", len(node.props), len(node.children)))
    for name, val in node.props:
        out += name.encode().ljust(32, b"\0")[:32]
        out += struct.pack("<I", len(val))
        out += val + b"\0" * (-len(val) & 3)
    for c in node.children:
        out += serialize(c)
    return bytes(out)


def build_adt(m, ramdisk=None, uart=True):
    root = Node("device-tree")

    chosen = root.child(Node("chosen"))
    chosen.prop("dram-base", u64(m["ram_base"]))
    chosen.prop("dram-size", u64(m["ram_end"] - m["ram_base"]))
    chosen.prop("debug-enabled", u32(1))
    chosen.prop("firmware-version", b"x04g-qemu\0")
    # XNU's early PRNG panics ("EntropyData needed ... but got ...") without it.
    # iBoot/pieboot provide this; a real X04G port should use the MT8167 TRNG.
    chosen.prop("random-seed", os.urandom(64))
    # arm_vm_prot_init() asserts that chosen/memory-map exists. An empty node is
    # enough: the TrustCache lookup inside it fails gracefully.
    memory_map = chosen.child(Node("memory-map"))
    if ramdisk:
        # IOFindBSDRoot() turns this (physical base, size) into /dev/md0.
        memory_map.prop("RAMDisk", u64(*ramdisk))

    # osfmk/arm/pmap.c asserts DTLookupEntry("/defaults") succeeds, then reads
    # the optional pmap-io-ranges property. An empty node is enough.
    root.child(Node("defaults"))

    cpus = root.child(Node("cpus"))
    cpus.prop("#address-cells", u32(1))
    cpus.prop("#size-cells", u32(0))
    for core in range(4):
        c = cpus.child(Node(f"cpu{core}"))
        c.prop("device_type", b"cpu\0")
        c.prop("compatible", m["compatible"].encode() + b"\0")
        c.prop("reg", u32(core))
        c.prop("cpu-id", u32(core))
        c.prop("cluster-id", u32(0))
        c.prop("timebase-frequency", u32(19_200_000))
        c.prop("clock-frequency", u32(1_200_000_000))
        c.prop("state", b"running\0" if core == 0 else b"stopped\0")

    soc = m["soc_base"]
    arm_io = root.child(Node("arm-io"))
    arm_io.prop("device_type", m["device_type"].encode() + b"\0")
    arm_io.prop("compatible", m["device_type"].encode() + b"\0arm-io\0")
    arm_io.prop("#address-cells", u32(1))
    arm_io.prop("#size-cells", u32(1))
    arm_io.prop("ranges", u64(0, soc, 0x1_0000_0000 - soc))

    pic = arm_io.child(Node("interrupt-controller"))
    pic.prop("interrupt-controller", b"master\0")
    pic.prop("reg", b"".join(u64(base - soc, size) for base, size in m["pic"]))

    timer = arm_io.child(Node("timer"))
    timer.prop("device_type", b"timer\0")
    timer.prop("reg", u64(m["timer"][0] - soc, m["timer"][1]))

    if uart:
        node = arm_io.child(Node("uart0"))
        node.prop("device_type", b"serial\0")
        node.prop("reg", u64(m["uart"][0] - soc, m["uart"][1]))
        for name, value in m["uart_props"].items():
            node.prop(name, u32(value))

    return serialize(root)


def build_boot_args(m, virt_base, phys_base, top_pa, adt_pa, adt_size, cmdline, video):
    ba = struct.pack("<HH4xQQQQ", 2, 2, virt_base, phys_base,
                     m["ram_end"] - phys_base, top_pa)
    # Boot_Video: base, display (0 = text console), row bytes, width, height, depth
    ba += struct.pack("<6Q", *video)
    ba += struct.pack("<I4xQ", 0, adt_pa)                # machineType, deviceTreeP
    ba += struct.pack("<I", adt_size)                    # deviceTreeLength
    cmd = cmdline.encode()[:255].ljust(256, b"\0")
    ba += cmd + struct.pack("<4xQQ", 0, m["ram_end"] - m["ram_base"])         # pad, bootFlags, memSizeActual
    assert len(ba) == 384, len(ba)
    return ba


def align_up(v, a):
    return (v + a - 1) & ~(a - 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kernel", required=True)
    ap.add_argument("--out", default="out/qemu")
    ap.add_argument("--machine", choices=MACHINES, default="raspi3b")
    ap.add_argument("--phys-base", type=lambda s: int(s, 0))
    ap.add_argument("--screen", metavar="WIDTHxHEIGHT",
                    help="give the kernel a 32-bit framebuffer at the end of RAM")
    ap.add_argument("--no-uart", action="store_true",
                    help="describe no serial port, as on the clock: log to the screen")
    ap.add_argument("--cmdline", default="debug=0x8 serial=3 keepsyms=1 -noprogress pl011=1")
    ap.add_argument("--ramdisk", help="file to pass as RAM disk md0; add rd=md0 to --cmdline")
    args = ap.parse_args()
    m = MACHINES[args.machine]
    ram_end = m["ram_end"]
    video = (0,) * 6
    if args.screen:
        width, height = map(int, args.screen.split("x"))
        fb_size = align_up(width * height * 4, SZ_2M)
        # Outside the memory the kernel manages, like the clock's own framebuffer.
        m = dict(m, ram_end=ram_end - fb_size)
        video = (m["ram_end"], 0, width * 4, width, height, 32)

    os.makedirs(args.out, exist_ok=True)
    data, segs, entry = parse_macho(args.kernel)
    vbase = min(s["vmaddr"] for s in segs)
    vend = max(s["vmaddr"] + s["vmsize"] for s in segs)
    virt_base = vbase & ~(SZ_2M - 1)
    phys_base = (args.phys_base or m["phys_base"]) & ~(SZ_2M - 1)

    rd_off = align_up(vend - virt_base, SZ_16K)
    disk = b""
    if args.ramdisk:
        with open(args.ramdisk, "rb") as f:
            disk = f.read()
    disk_size = align_up(len(disk), SZ_16K)
    adt = build_adt(m, (phys_base + rd_off, disk_size) if disk else None,
                    uart=not args.no_uart)
    dt_off = rd_off + disk_size
    ba_off = align_up(dt_off + len(adt), SZ_16K)
    top_off = align_up(ba_off + 384, SZ_16K)

    if phys_base + top_off >= m["ram_end"]:
        raise SystemExit("kernel image does not fit below RAM_END")

    img = bytearray(top_off)
    for s in segs:
        if not s["filesize"]:
            continue
        off = s["vmaddr"] - virt_base
        img[off:off + s["filesize"]] = data[s["fileoff"]:s["fileoff"] + s["filesize"]]

    adt_pa = phys_base + dt_off
    ba_pa = phys_base + ba_off
    ba = build_boot_args(m, virt_base, phys_base, phys_base + top_off,
                         virt_base + dt_off, len(adt), args.cmdline, video)
    img[rd_off:rd_off + len(disk)] = disk
    img[dt_off:dt_off + len(adt)] = adt
    img[ba_off:ba_off + len(ba)] = ba

    entry_pa = entry - virt_base + phys_base
    stub_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stub", m["stub"])
    if os.path.exists(stub_path):
        # stub.S prints a PL011 marker; the last 16 bytes are the two addresses.
        stub = bytearray(open(stub_path, "rb").read())
        stub[-16:-8] = struct.pack("<Q", ba_pa)
        stub[-8:] = struct.pack("<Q", entry_pa)
        stub = bytes(stub)
    else:
        stub = struct.pack("<4I2Q", 0x58000080, 0x580000a1, 0xd61f0020,
                           0xd503201f, ba_pa, entry_pa)

    open(os.path.join(args.out, "ram.bin"), "wb").write(img)
    open(os.path.join(args.out, "stub.bin"), "wb").write(stub)
    stub_pa = m["stub_pa"]
    cmd = (f"qemu-system-aarch64 {m['qemu']} "
           f"-device loader,file={args.out}/stub.bin,addr=0x{stub_pa:x},force-raw=on "
           f"-device loader,file={args.out}/ram.bin,addr=0x{phys_base:x},force-raw=on "
           f"-device loader,addr=0x{stub_pa:x},cpu-num=0 -no-reboot")
    open(os.path.join(args.out, "run.txt"), "w").write(cmd + "\n")

    print(f"kernel   : {args.kernel}")
    print(f"segments : {len(segs)}  va 0x{vbase:x}-0x{vend:x}  entry 0x{entry:x}")
    print(f"virtBase : 0x{virt_base:x}")
    print(f"physBase : 0x{phys_base:x}")
    if disk:
        print(f"RAM disk : pa 0x{phys_base + rd_off:x}  {disk_size} bytes")
    print(f"ADT      : pa 0x{adt_pa:x}  {len(adt)} bytes")
    print(f"boot_args: pa 0x{ba_pa:x}  {len(ba)} bytes")
    print(f"entry_pa : 0x{entry_pa:x}")
    if args.screen:
        print(f"screen   : pa 0x{video[0]:x}  {width}x{height}, {width * 4} bytes per row")
    print(f"image    : {top_off} bytes -> {args.out}/ram.bin")
    print(f"run      : {cmd}")


if __name__ == "__main__":
    main()
