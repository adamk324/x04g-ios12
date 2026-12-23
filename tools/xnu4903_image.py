#!/usr/bin/env python3
"""Build a QEMU raspi3b boot image for an XNU 4903 ARM64 Mach-O kernel.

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

# BCM2837 / QEMU raspi3b
SOC_BASE = 0x3F000000          # peripheral base
LOCAL_BASE = 0x40000000        # ARM local block: timer + IRQ routing
GIC_BASE = 0x40041000          # GIC-400 distributor
RAM_END = 0x3F000000           # with -m 1G, peripherals start here
STUB_PA = 0x80000
UART_PL011 = 0x3F201000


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


def build_adt(ramdisk=None):
    root = Node("device-tree")

    chosen = root.child(Node("chosen"))
    chosen.prop("dram-base", u64(0))
    chosen.prop("dram-size", u64(RAM_END))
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
        c.prop("compatible", b"arm,cortex-a53\0")
        c.prop("reg", u32(core))
        c.prop("cpu-id", u32(core))
        c.prop("cluster-id", u32(0))
        c.prop("timebase-frequency", u32(19_200_000))
        c.prop("clock-frequency", u32(1_200_000_000))
        c.prop("state", b"running\0" if core == 0 else b"stopped\0")

    arm_io = root.child(Node("arm-io"))
    arm_io.prop("device_type", b"bcm2837-io\0")
    arm_io.prop("compatible", b"bcm2837-io\0arm-io\0")
    arm_io.prop("#address-cells", u32(1))
    arm_io.prop("#size-cells", u32(1))
    arm_io.prop("ranges", u64(0, SOC_BASE, 0x1_0000_0000 - SOC_BASE))

    pic = arm_io.child(Node("interrupt-controller"))
    pic.prop("interrupt-controller", b"master\0")
    pic.prop("reg", u64(LOCAL_BASE - SOC_BASE, 0x1000))

    timer = arm_io.child(Node("timer"))
    timer.prop("device_type", b"timer\0")
    timer.prop("reg", u64(LOCAL_BASE - SOC_BASE, 0x1000))

    uart = arm_io.child(Node("uart0"))
    uart.prop("device_type", b"serial\0")
    uart.prop("reg", u64(UART_PL011 - SOC_BASE, 0x1000))

    return serialize(root)


def build_boot_args(virt_base, phys_base, top_pa, adt_pa, adt_size, cmdline):
    ba = struct.pack("<HH4xQQQQ", 2, 2, virt_base, phys_base,
                     RAM_END - phys_base, top_pa)
    ba += struct.pack("<6Q", 0, 0, 0, 0, 0, 0)          # Boot_Video
    ba += struct.pack("<I4xQ", 0, adt_pa)                # machineType, deviceTreeP
    ba += struct.pack("<I", adt_size)                    # deviceTreeLength
    cmd = cmdline.encode()[:255].ljust(256, b"\0")
    ba += cmd + struct.pack("<4xQQ", 0, RAM_END)         # pad, bootFlags, memSizeActual
    assert len(ba) == 384, len(ba)
    return ba


def align_up(v, a):
    return (v + a - 1) & ~(a - 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kernel", required=True)
    ap.add_argument("--out", default="out/qemu")
    ap.add_argument("--phys-base", type=lambda s: int(s, 0), default=0x10000000)
    ap.add_argument("--cmdline", default="debug=0x8 serial=3 keepsyms=1 -noprogress pl011=1")
    ap.add_argument("--ramdisk", help="file to pass as RAM disk md0; add rd=md0 to --cmdline")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    data, segs, entry = parse_macho(args.kernel)
    vbase = min(s["vmaddr"] for s in segs)
    vend = max(s["vmaddr"] + s["vmsize"] for s in segs)
    virt_base = vbase & ~(SZ_2M - 1)
    phys_base = args.phys_base & ~(SZ_2M - 1)

    rd_off = align_up(vend - virt_base, SZ_16K)
    disk = b""
    if args.ramdisk:
        with open(args.ramdisk, "rb") as f:
            disk = f.read()
    disk_size = align_up(len(disk), SZ_16K)
    adt = build_adt((phys_base + rd_off, disk_size) if disk else None)
    dt_off = rd_off + disk_size
    ba_off = align_up(dt_off + len(adt), SZ_16K)
    top_off = align_up(ba_off + 384, SZ_16K)

    if phys_base + top_off >= RAM_END:
        raise SystemExit("kernel image does not fit below RAM_END")

    img = bytearray(top_off)
    for s in segs:
        if not s["filesize"]:
            continue
        off = s["vmaddr"] - virt_base
        img[off:off + s["filesize"]] = data[s["fileoff"]:s["fileoff"] + s["filesize"]]

    adt_pa = phys_base + dt_off
    ba_pa = phys_base + ba_off
    ba = build_boot_args(virt_base, phys_base, phys_base + top_off,
                         virt_base + dt_off, len(adt), args.cmdline)
    img[rd_off:rd_off + len(disk)] = disk
    img[dt_off:dt_off + len(adt)] = adt
    img[ba_off:ba_off + len(ba)] = ba

    entry_pa = entry - virt_base + phys_base
    stub_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stub", "stub.bin")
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
    cmd = (f"qemu-system-aarch64 -M raspi3b -cpu cortex-a53 -smp 4 -m 1G "
           f"-display none -serial file:serial0.txt "
           f"-device loader,file={args.out}/stub.bin,addr=0x{STUB_PA:x},force-raw=on "
           f"-device loader,file={args.out}/ram.bin,addr=0x{phys_base:x},force-raw=on "
           f"-device loader,addr=0x{STUB_PA:x},cpu-num=0 -no-reboot")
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
    print(f"image    : {top_off} bytes -> {args.out}/ram.bin")
    print(f"run      : {cmd}")


if __name__ == "__main__":
    main()
