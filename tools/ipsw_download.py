#!/usr/bin/env python3
"""Download one entry from an Apple IPSW over HTTP Range, without the rest.

Usage:
  python ipsw_download.py --device iPhone6,1 --version 12.5.8 --entry .dmg --out out/root.dmg
"""

import argparse
import os
import struct
import sys
import zlib

from ipsw_probe import find_ipsw, http_range, zip_entries

CHUNK = 8 << 20


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="iPhone6,1")
    ap.add_argument("--version", default="12.5.8")
    ap.add_argument("--entry", default=".dmg", help="substring; largest match is used")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    fw = find_ipsw(args.device, args.version)
    url = fw["url"]
    entries = zip_entries(url, fw["filesize"])
    matches = [e for e in entries if args.entry in e["name"]]
    if not matches:
        raise SystemExit(f"no entry matching {args.entry!r}")
    e = max(matches, key=lambda x: x["usize"])
    print(f"entry    : {e['name']}")
    print(f"size     : {e['usize']} bytes (method {e['method']})")
    print(f"output   : {args.out}")

    h = http_range(url, e["local_off"], e["local_off"] + 29)
    nlen, elen = struct.unpack_from("<HH", h, 26)
    start = e["local_off"] + 30 + nlen + elen

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "wb") as f:
        done = 0
        dec = zlib.decompressobj(-15) if e["method"] == 8 else None
        while done < e["csize"]:
            end = min(done + CHUNK, e["csize"]) - 1
            buf = http_range(url, start + done, start + end)
            if dec is not None:
                buf = dec.decompress(buf)
            f.write(buf)
            done = end + 1
            print(f"  {done / 1048576:8.1f} / {e['csize'] / 1048576:.1f} MiB", flush=True)
    print("done")


if __name__ == "__main__":
    main()
