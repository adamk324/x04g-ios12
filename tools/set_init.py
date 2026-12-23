#!/usr/bin/env python3
"""Put a program into the /sbin/launchd placeholder of an HFS+ test image.

Usage: python tools/set_init.py --image out/hfs-test.img --init out/init.macho \\
           --out out/hfs-root.img
"""
import argparse

SECTOR = 512
SECTORS = 128
MARK = b"X04G-INIT-PLACEHOLDER %04d\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--image", required=True)
    ap.add_argument("--init", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    with open(args.image, "rb") as f:
        image = bytearray(f.read())
    with open(args.init, "rb") as f:
        init = f.read()
    size = SECTOR * SECTORS
    if len(init) > size:
        raise SystemExit(f"{args.init} is {len(init)} bytes; the placeholder holds {size}")

    start = image.find(MARK % 0)
    if start < 0 or image.find(MARK % 0, start + 1) >= 0:
        raise SystemExit("expected exactly one placeholder in the image")
    for i in range(SECTORS):
        if not image.startswith(MARK % i, start + i * SECTOR):
            raise SystemExit("the placeholder is not contiguous in the image")
    image[start:start + size] = init.ljust(size, b"\0")

    with open(args.out, "wb") as f:
        f.write(image)
    print(f"{args.out}: {len(init)}-byte init at offset {start:#x}")


if __name__ == "__main__":
    main()
