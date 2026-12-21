#!/usr/bin/env python3
"""Probe an Apple IPSW without downloading the whole file.

Reads the ZIP central directory over HTTP Range, prints payload inventory,
inflates BuildManifest.plist and reports the format/encryption of the largest
DMG and the kernelcache.

Usage:
  python ipsw_probe.py --device iPhone6,1 --version 12.5.8
"""

import argparse
import io
import json
import plistlib
import struct
import urllib.request
import zlib

UA = {"User-Agent": "curl/8.4.0"}


def http_range(url, start, end):
    req = urllib.request.Request(url, headers={**UA, "Range": f"bytes={start}-{end}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        if r.status != 206:
            raise RuntimeError(f"server ignored Range (status {r.status})")
        return r.read()


def http_head_size(url):
    req = urllib.request.Request(url, method="HEAD", headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(r.headers["Content-Length"])


def find_ipsw(device, version):
    url = f"https://api.ipsw.me/v4/device/{device}?type=ipsw"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        data = json.load(r)
    for fw in data["firmwares"]:
        if fw["version"] == version:
            return fw
    raise SystemExit(f"{version} not found for {device}")


def zip_entries(url, size):
    tail_len = min(65536, size)
    tail = http_range(url, size - tail_len, size - 1)
    eocd = tail.rfind(b"PK\x05\x06")
    if eocd < 0:
        raise RuntimeError("no EOCD")
    _, _, _, _, n, cd_size, cd_off, _ = struct.unpack_from("<IHHHHIIH", tail, eocd)
    cd = http_range(url, cd_off, cd_off + cd_size - 1)
    entries, p = [], 0
    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02":
        (_, _, _, _, method, _, _, _, csize, usize, nlen, elen, clen,
         _, _, _, local_off) = struct.unpack_from("<IHHHHHHIIIHHHHHII", cd, p)
        name = cd[p + 46:p + 46 + nlen].decode("utf-8", "replace")
        entries.append(dict(name=name, method=method, csize=csize,
                            usize=usize, local_off=local_off))
        p += 46 + nlen + elen + clen
    return entries


def read_entry(url, e):
    hdr = http_range(url, e["local_off"], e["local_off"] + 29)
    nlen, elen = struct.unpack_from("<HH", hdr, 26)
    start = e["local_off"] + 30 + nlen + elen
    raw = http_range(url, start, start + e["csize"] - 1)
    if e["method"] == 0:
        return raw
    if e["method"] == 8:
        return zlib.decompress(raw, -15)
    raise RuntimeError(f"unsupported method {e['method']}")


def identify(data):
    facts = []
    if data[:4] == b"encr":
        facts.append("ENCRYPTED (encr header)")
    if data[:4] in (b"IMG4", b"IM4P", b"IM4M"):
        facts.append("IMG4 container: " + data[:4].decode())
        # IM4P: magic(4) type(4) description (NUL string) then payload
        desc_end = data.find(b"\x00", 8)
        if desc_end > 0:
            facts.append("IM4P type=" + data[4:8].decode("ascii", "replace")
                         + " desc=" + data[8:desc_end].decode("ascii", "replace"))
    if data[:4] == b"koly":
        facts.append("UDIF trailer at start (unusual)")
    if len(data) > 1028 and data[1024:1026] == b"H+":
        facts.append("HFS+ volume header at 1024")
    if len(data) > 36 and data[32:36] == b"NXSB":
        facts.append("APFS container superblock (NXSB)")
    macho = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
    if macho in (0xFEEDFACF, 0xFEEDFACE, 0xCAFEBABE):
        facts.append(f"Mach-O magic 0x{macho:08x}")
    if not facts:
        facts.append("no known magic in first bytes: " + data[:16].hex())
    return facts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default="iPhone6,1")
    ap.add_argument("--version", default="12.5.8")
    ap.add_argument("--list-only", action="store_true",
                    help="only list the ZIP payload inventory, skip plist/kernelcache")
    args = ap.parse_args()

    fw = find_ipsw(args.device, args.version)
    url, size = fw["url"], fw["filesize"]
    print(f"device   : {args.device}")
    print(f"version  : {args.version} ({fw['buildid']})")
    print(f"ipsw     : {url}")
    print(f"size     : {size} bytes ({size / 1048576:.1f} MiB)")

    entries = zip_entries(url, size)
    print(f"entries  : {len(entries)}")
    for e in sorted(entries, key=lambda x: -x["usize"])[:15]:
        print(f"  {e['usize'] / 1048576:8.1f} MiB  {e['name']}")

    if args.list_only:
        return

    bm = next((e for e in entries if e["name"] == "BuildManifest.plist"), None)
    if bm:
        pl = plistlib.loads(read_entry(url, bm))
        print("\nBuildManifest:")
        for k in ("ProductVersion", "ProductBuildVersion", "ProductType",
                  "ProductName", "BuildEngine"):
            if k in pl:
                print(f"  {k}: {pl[k]}")
        ident = (pl.get("BuildIdentities") or [{}])[0]
        info = ident.get("Info", {})
        for k in ("DeviceClass", "Variant", "FirmwareVariant", "IsCydiaExcluded"):
            if k in info:
                print(f"  Info.{k}: {info[k]}")
        manifest = ident.get("Manifest", {})
        for name in ("SystemImage", "RestoreRamDisk", "KernelCache", "iBoot",
                     "RestoreDeviceTree", "SEP"):
            if name in manifest:
                m = manifest[name]
                info = m.get("Info", {})
                print(f"  {name}: path={m.get('Digest', {}).get('Key', '') if False else info.get('Path', '?')} "
                      f"size={m.get('Info', {}).get('Size', '?')}")

    def data_start(e):
        h = http_range(url, e["local_off"], e["local_off"] + 29)
        nlen, elen = struct.unpack_from("<HH", h, 26)
        return e["local_off"] + 30 + nlen + elen

    largest = max((e for e in entries if e["name"].endswith(".dmg")), key=lambda x: x["usize"])
    print(f"\nlargest DMG: {largest['name']} ({largest['usize'] / 1048576:.1f} MiB)")
    if largest["method"] == 0:
        start = data_start(largest)
        hdr = http_range(url, start, start + 8191)
        for f in identify(hdr):
            print("  " + f)
        # UDIF trailer: last 512 bytes of the entry
        trailer = http_range(url, start + largest["csize"] - 512, start + largest["csize"] - 1)
        if trailer[:4] == b"koly":
            for off in (0xD0, 0xD8, 0xE0):
                xml_off, xml_len = struct.unpack_from("<QQ", trailer, off)
                if 0 < xml_off < largest["csize"] and 0 < xml_len < 4_000_000:
                    xml = http_range(url, start + xml_off, start + xml_off + xml_len - 1)
                    if b"<plist" in xml:
                        text = xml.decode("utf-8", "replace")
                        print(f"  UDIF plist at trailer+0x{off:x}: {xml_len} bytes")
                        print("  encrypted-mentions:", [l.strip()[:160] for l in text.splitlines() if "ncrypt" in l][:5])
                        names = [l.strip()[:120] for l in text.splitlines() if "<key>Name</key>" in l or "<string>disk image" in l]
                        print("  plist names:", names[:8])
                        break
        # try zlib on the data fork
        chunk = http_range(url, start, start + 65535)
        try:
            d = zlib.decompressobj()
            out = d.decompress(chunk)
            print(f"  first chunk inflates: {len(out)} bytes, starts {out[:24].hex()}")
        except Exception as ex:
            print(f"  first chunk not zlib: {ex}")

    kc = next((e for e in entries if e["name"].startswith("kernelcache")), None)
    if kc:
        print(f"\nkernelcache: {kc['name']} ({kc['usize'] / 1048576:.1f} MiB)")
        raw = read_entry(url, kc)          # honours stored/deflate
        for f in identify(raw[:65536]):
            print("  " + f)
        print("  first 16 bytes:", raw[:16].hex())
        print("  last 16 bytes :", raw[-16:].hex())


if __name__ == "__main__":
    main()
