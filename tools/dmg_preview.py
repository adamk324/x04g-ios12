#!/usr/bin/env python3
"""Identify the filesystem inside an IPSW's UDIF DMG without downloading it all.

Reads the koly trailer and XML plist over HTTP Range, then reconstructs the
first N MiB of the disk image from the mish run table (zero/raw/zlib runs).

Usage:
  python dmg_preview.py --device iPhone6,1 --version 12.5.8 --prefix-mb 8
"""

import argparse
import base64
import plistlib
import struct
import zlib

from ipsw_probe import find_ipsw, http_range, zip_entries


def data_start(url, e):
    h = http_range(url, e["local_off"], e["local_off"] + 29)
    nlen, elen = struct.unpack_from("<HH", h, 26)
    return e["local_off"] + 30 + nlen + elen


def read_plist(url, start, size, debug=False):
    span = min(1 << 20, size)
    tail = http_range(url, start + size - span, start + size - 1)
    if debug:
        print("tail markers: " + ", ".join(
            f"{m!r}@{tail.rfind(m)}" for m in (b"koly", b"mish", b"<?xml", b"<plist", b"bplist")))
        print("last 64 bytes: " + tail[-64:].hex())
    for marker in (b"<?xml", b"<plist", b"bplist"):
        i = tail.rfind(marker)
        if i >= 0:
            if marker == b"bplist":
                return plistlib.loads(tail[i:])
            end = tail.find(b"</plist>", i)
            return plistlib.loads(tail[i:end + 8])
    raise RuntimeError("no plist found in final 1 MiB")


def runs_from_mish(blob):
    if blob[:4] != b"mish":
        raise RuntimeError("not a mish block")
    runs, p = [], 0xCC
    while p + 40 <= len(blob):
        rtype, comment, sector, count, coff, clen = struct.unpack_from(">IIQQQQ", blob, p)
        if rtype == 0xFFFFFFFF:
            break
        runs.append((rtype, sector, count, coff, clen))
        p += 40
    return runs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="iPhone6,1")
    ap.add_argument("--version", default="12.5.8")
    ap.add_argument("--entry", default=".dmg")
    ap.add_argument("--prefix-mb", type=int, default=8)
    ap.add_argument("--part", type=int, default=-1, help="reconstruct only this blkx partition")
    ap.add_argument("--out", default="")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    fw = find_ipsw(args.device, args.version)
    url = fw["url"]
    entries = zip_entries(url, fw["filesize"])
    dmg = max((e for e in entries if args.entry in e["name"]), key=lambda x: x["usize"])
    start = data_start(url, dmg)
    print(f"entry: {dmg['name']} ({dmg['usize'] / 1048576:.1f} MiB)")

    pl = read_plist(url, start, dmg["csize"], debug=args.debug)
    print(f"plist keys: {list(pl.keys())}")
    props = pl.get("Properties", {})
    print(f"Properties: {props}")
    blkx = pl.get("resource-fork", {}).get("blkx", [])
    print(f"blkx partitions: {len(blkx)}")
    for i, part in enumerate(blkx):
        blob = base64.b64decode(part["Data"]) if isinstance(part["Data"], str) else part["Data"]
        runs = runs_from_mish(blob)
        print(f"  [{i}] {part.get('Name', '?')}  runs={len(runs)}  "
              f"mish_sectors={struct.unpack_from('>Q', blob, 16)[0]}")

    # rebuild prefix from all runs of all partitions, in sector order (first partition first)
    want = args.prefix_mb * 1024 * 1024
    out = bytearray()
    used = 0
    selected = blkx if args.part < 0 else [blkx[args.part]]
    for part in selected:
        if len(out) >= want:
            break
        blob = base64.b64decode(part["Data"]) if isinstance(part["Data"], str) else part["Data"]
        for rtype, sector, count, coff, clen in runs_from_mish(blob):
            if len(out) >= want:
                break
            n = count * 512
            if rtype == 0x00000000:
                out += b"\x00" * n
            elif rtype == 0x00000001:
                out += http_range(url, start + coff, start + coff + clen - 1)
            elif rtype == 0x00000002:
                out += b"\x00" * n
            elif rtype == 0x80000005:
                raw = http_range(url, start + coff, start + coff + clen - 1)
                out += zlib.decompress(raw)
                used += 1
            elif rtype == 0x80000006:
                import bz2
                raw = http_range(url, start + coff, start + coff + clen - 1)
                out += bz2.decompress(raw)
            elif rtype == 0x7FFFFFFE:
                continue
            else:
                print(f"  stop: unsupported run type 0x{rtype:08x} at sector {sector}")
                break
    img = bytes(out[:want])
    print(f"reconstructed {len(img)} bytes ({used} zlib runs)")
    if len(img) >= 1024 + 2:
        if img[1024:1026] == b"H+":
            print("filesystem: HFS+ (volume header at 1024)")
        elif img[32:36] == b"NXSB":
            print("filesystem: APFS (container superblock NXSB at 32)")
        elif img[0:2] == b"NX":
            print("filesystem: APFS? first bytes " + img[:16].hex())
        else:
            print("filesystem: unknown; first 32 bytes " + img[:32].hex())
    if args.out:
        import os
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "wb") as f:
            f.write(img)
        print("prefix written to", args.out)


if __name__ == "__main__":
    main()
