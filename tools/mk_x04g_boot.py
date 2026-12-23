#!/usr/bin/env python3
"""Build a fastboot-bootable boot image for the XNU MT8167 kernel on the X04G clock.

The clock's LK (Little Kernel), on the 64N2 path, decompresses the boot image's
kernel (gzip) to 0x40080000 and jumps there in AArch64. So we build ONE blob:

    0x40080000  shim (stub_x04g.bin): drop to EL1, enter XNU with x0 = boot_args
    0x40200000  XNU Mach-O segments        (phys_base)
                RAM disk (HFS+ root -> md0)
                Apple Device Tree (ADT): MT8167 GIC at 0x10310000, UART, timer
                boot_args: framebuffer at 0x7f2c0000, 480x800 a8r8g8b8

gzip the blob, and wrap it in a boot image whose header is cloned from the
user's own stock boot.img (so the stock LK accepts it), with:
    kernel_addr = 0x40080000, bootopt last field = 64N2, the stock DTB section.

This writes nothing to the clock. Boot it with:  fastboot boot x04g-xnu.img

Usage:
  python mk_x04g_boot.py --kernel out/kernel.development.mt8167.unstripped \\
      --ramdisk out/hfs-root.img --stock <stock boot.img> --out out/x04g-xnu.img
"""

import argparse
import gzip
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from xnu4903_image import parse_macho, build_adt, build_boot_args, align_up, SZ_2M, SZ_16K

# The clock, as the kernel's device tree will describe it. The same kernel binary
# runs on QEMU's virt machine; only these addresses differ (read from the stock
# device tree: mt8516.dtsi GIC, mt8167 framebuffer measured over ADB).
CLOCK = dict(
    ram_base=0x40000000,
    ram_end=0x54000000,          # XNU-managed RAM ends below persistent_ram/ATF
    phys_base=0x40200000,        # kernel load (2 MiB after the shim at 0x40080000)
    device_type="mt8167-io", compatible="arm,cortex-a35",
    soc_base=0x10000000,
    pic=[(0x10310000, 0x1000), (0x1032F000, 0x2000)],   # GIC-400 GICD, GICC
    timer=(0x10200000, 0x1000),  # must exist in the ADT; never accessed
    uart=(0x11005000, 0x1000), uart_props={"reg-shift": 0},
)
BLOB_BASE = 0x40080000           # where LK decompresses the kernel and jumps
FB_ADDR, FB_W, FB_H = 0x7F2C0000, 480, 800

# Firmware-owned RAM measured on the unit (/proc/iomem): the decompressed blob
# must not reach these.
FW_HOLES = [(0x54400000, 0x54500000, "persistent_ram"),
            (0x54600000, 0x54630000, "ATF"),
            (0x7F000000, 0x80000000, "LK/framebuffer")]


# XNU's console palette (osfmk/console/video_console.c, vc_colors): 8 colours,
# each as 8-, 16-, 32- and 30-bit values. This is the 32-bit column.
VC_COLORS_32 = (0x000000, 0xFF0000, 0x00FF00, 0xFFFF00, 0x0000FF, 0xFF00FF, 0x00FFFF, 0xFFFFFF)


def opaque_console(data):
    """Give the console colours an alpha of 0xff. The clock's display blends the
    framebuffer by alpha and XNU leaves it 0, which makes all text invisible."""
    hits = [o for o in range(0, len(data) - 128, 4)
            if data[o:o + 4] == b"\xff\xff\xff\xff" and
            struct.unpack_from("<32I", data, o)[2::4] == VC_COLORS_32]
    if len(hits) != 1:
        raise SystemExit(f"console palette found {len(hits)} times in the kernel, expected 1")
    data = bytearray(data)
    for n, colour in enumerate(VC_COLORS_32):
        struct.pack_into("<I", data, hits[0] + 16 * n + 8, 0xFF000000 | colour)
    return bytes(data)


def build_blob(kernel, ramdisk, cmdline, shim_path, m=CLOCK,
               fb=(FB_ADDR, FB_W, FB_H), uart=False, blob_base=BLOB_BASE):
    m = dict(m)
    data, segs, entry = parse_macho(kernel)
    data = opaque_console(data)
    vbase = min(s["vmaddr"] for s in segs)
    vend = max(s["vmaddr"] + s["vmsize"] for s in segs)
    virt_base = vbase & ~(SZ_2M - 1)

    shim = bytearray(open(shim_path, "rb").read())
    phys_base = align_up(blob_base + len(shim), SZ_2M)

    rd_off = align_up(vend - virt_base, SZ_16K)
    disk = open(ramdisk, "rb").read() if ramdisk else b""
    disk_size = align_up(len(disk), SZ_16K)
    adt = build_adt(m, (phys_base + rd_off, disk_size) if disk else None, uart=uart)
    dt_off = rd_off + disk_size
    ba_off = align_up(dt_off + len(adt), SZ_16K)
    top_off = align_up(ba_off + 384, SZ_16K)

    top_pa = phys_base + top_off
    if top_pa >= m["ram_end"]:
        raise SystemExit(f"image top 0x{top_pa:x} reaches managed RAM end 0x{m['ram_end']:x}")
    if m is CLOCK or m.get("soc_base") == CLOCK["soc_base"]:
        for a, b, owner in FW_HOLES:
            if blob_base < b and top_pa > a:
                raise SystemExit(f"image 0x{blob_base:x}-0x{top_pa:x} overlaps {owner} 0x{a:x}-0x{b:x}")

    img = bytearray(top_off)
    for s in segs:
        if s["filesize"]:
            o = s["vmaddr"] - virt_base
            img[o:o + s["filesize"]] = data[s["fileoff"]:s["fileoff"] + s["filesize"]]

    video = (fb[0], 0, fb[1] * 4, fb[1], fb[2], 32) if fb else (0,) * 6
    ba = build_boot_args(m, virt_base, phys_base, top_pa,
                         virt_base + dt_off, len(adt), cmdline, video)
    img[rd_off:rd_off + len(disk)] = disk
    img[dt_off:dt_off + len(adt)] = adt
    img[ba_off:ba_off + len(ba)] = ba

    entry_pa = entry - virt_base + phys_base
    ba_pa = phys_base + ba_off
    shim[-16:-8] = struct.pack("<Q", ba_pa)
    shim[-8:] = struct.pack("<Q", entry_pa)

    koff = phys_base - blob_base
    blob = bytearray(koff + len(img))
    blob[:len(shim)] = shim
    blob[koff:koff + len(img)] = img
    info = dict(phys_base=phys_base, entry_pa=entry_pa, ba_pa=ba_pa, top=top_pa,
                adt=len(adt), rd=(phys_base + rd_off, disk_size) if disk else None,
                virt_base=virt_base, size=len(blob))
    return bytes(blob), info


def sections(hdr_bytes):
    (magic, ksz, kaddr, rsz, raddr, ssz, saddr, tags, psize, hdrv, osver) = \
        struct.unpack_from("<8sIIIIIIIIII", hdr_bytes, 0)
    return dict(magic=magic, ksz=ksz, kaddr=kaddr, rsz=rsz, raddr=raddr, ssz=ssz,
                saddr=saddr, tags=tags, psize=psize, hdrv=hdrv, osver=osver)


def stock_dtb(stock):
    """Extract the stock DTB section, so LK's v2 DTB handling behaves as it does
    for the stock image (our shim ignores whatever DT LK passes)."""
    s = open(stock, "rb").read()
    h = sections(s)
    if h["magic"] != b"ANDROID!" or h["hdrv"] != 2:
        raise SystemExit("stock boot image is not header v2")
    dtb_size, = struct.unpack_from("<I", s, 1648)
    p = h["psize"]
    def npages(n):
        return (n + p - 1) // p
    off = p  # header page
    off += npages(h["ksz"]) * p
    off += npages(h["rsz"]) * p
    off += npages(h["ssz"]) * p
    recsz, = struct.unpack_from("<I", s, 1632)
    off += npages(recsz) * p
    return s[off:off + dtb_size], h


def make_bootimg(kernel_payload, ramdisk, dtb, h, cmdline, out):
    p = h["psize"]
    pad = lambda b: b + b"\0" * (-len(b) % p)
    name = b"\0" * 16
    cmd = cmdline.encode()[:512].ljust(512, b"\0")
    extra = b"\0" * 1024

    # boot image v2 id: sha1 over each section and its length (AOSP mkbootimg).
    sha = hashlib.sha1()
    for part in (kernel_payload, ramdisk, b""):
        sha.update(part)
        sha.update(struct.pack("<I", len(part)))
    sha.update(dtb)
    sha.update(struct.pack("<I", len(dtb)))
    img_id = sha.digest().ljust(32, b"\0")

    hdr = struct.pack("<8sIIIIIIIIII",
                      b"ANDROID!", len(kernel_payload), 0x40080000,
                      len(ramdisk), h["raddr"], 0, h["saddr"],
                      h["tags"], p, 2, h["osver"])
    hdr += name + cmd + img_id + extra
    hdr += struct.pack("<IQ", 0, 0)          # recovery_dtbo size, offset
    hdr += struct.pack("<I", 1660)           # header_size
    hdr += struct.pack("<IQ", len(dtb), h["tags"])   # dtb size, addr
    hdr = pad(hdr)

    out_bytes = hdr + pad(kernel_payload) + pad(ramdisk) + pad(dtb)
    open(out, "wb").write(out_bytes)
    return len(out_bytes)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("--kernel", default="out/kernel.development.mt8167.unstripped")
    ap.add_argument("--ramdisk", default="out/hfs-root.img")
    ap.add_argument("--stock", required=True, help="the user's stock boot.img, for the header + DTB")
    ap.add_argument("--shim", default=os.path.join(here, "stub", "stub_x04g.bin"))
    ap.add_argument("--out", default="out/x04g-xnu.img")
    ap.add_argument("--cmdline", default="debug=0x8 keepsyms=1 -noprogress cpu-factor=100 rd=md0")
    ap.add_argument("--blob-out", help="also write the raw (ungzipped) blob here")
    args = ap.parse_args()

    blob, info = build_blob(args.kernel, args.ramdisk, args.cmdline, args.shim)
    gz = gzip.compress(blob, 6)
    dtb, h = stock_dtb(args.stock)
    size = make_bootimg(gz, b"", dtb, h, "bootopt=64S3,32N2,64N2", args.out)

    if args.blob_out:
        open(args.blob_out, "wb").write(blob)

    print(f"kernel     : {args.kernel}")
    print(f"virtBase   : 0x{info['virt_base']:x}")
    print(f"blob base  : 0x{BLOB_BASE:x}  (shim)")
    print(f"physBase   : 0x{info['phys_base']:x}  (kernel)")
    if info["rd"]:
        print(f"RAM disk   : pa 0x{info['rd'][0]:x}  {info['rd'][1]} bytes")
    print(f"boot_args  : pa 0x{info['ba_pa']:x}")
    print(f"entry      : pa 0x{info['entry_pa']:x}")
    print(f"image top  : 0x{info['top']:x}  (managed RAM ends 0x{CLOCK['ram_end']:x})")
    print(f"blob       : {info['size']} bytes -> gzip {len(gz)} bytes")
    print(f"framebuffer: 0x{FB_ADDR:x}  {FB_W}x{FB_H} a8r8g8b8")
    print(f"stock DTB  : {len(dtb)} bytes (reused)")
    print(f"boot image : {size} bytes -> {args.out}")
    print(f"\nflash-free boot:  fastboot boot {args.out}")


if __name__ == "__main__":
    main()
