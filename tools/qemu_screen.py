#!/usr/bin/env python3
"""Save the guest's framebuffer as a PNG, to see what the clock's screen would show.

Start QEMU with -qmp tcp:127.0.0.1:4444,server,nowait and an image built with
xnu4903_image.py --screen, which prints the framebuffer address. Then:

  python tools/qemu_screen.py --addr 0x7fe00000 --size 480x800 --out screen.png
"""
import argparse
import json
import os
import socket
import struct
import tempfile
import zlib


def qmp(port, *commands):
    with socket.create_connection(("127.0.0.1", port), timeout=15) as s:
        f = s.makefile("rw")
        f.readline()                    # greeting
        for name, args in (("qmp_capabilities", {}),) + commands:
            f.write(json.dumps({"execute": name, "arguments": args}) + "\n")
            f.flush()
            while True:
                reply = json.loads(f.readline())
                if "error" in reply:
                    raise SystemExit(f"{name}: {reply['error']['desc']}")
                if "return" in reply:
                    break


def png(width, height, pixels):
    """pixels: 32-bit little-endian xRGB, as XNU draws them."""
    rows = bytearray()
    for y in range(height):
        row = pixels[y * width * 4:(y + 1) * width * 4]
        rgb = bytearray(width * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = row[2::4], row[1::4], row[0::4]
        rows += b"\0" + rgb

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data +
                struct.pack(">I", zlib.crc32(kind + data)))

    return (b"\x89PNG\r\n\x1a\n" +
            chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b""))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--addr", type=lambda s: int(s, 0), required=True)
    ap.add_argument("--size", default="480x800")
    ap.add_argument("--port", type=int, default=4444)
    ap.add_argument("--out", default="out/screen.png")
    args = ap.parse_args()
    width, height = map(int, args.size.split("x"))

    with tempfile.TemporaryDirectory() as tmp:
        raw = os.path.join(tmp, "fb.raw").replace("\\", "/")
        qmp(args.port, ("pmemsave", dict(val=args.addr, size=width * height * 4, filename=raw)))
        with open(raw, "rb") as f:
            pixels = f.read()
    with open(args.out, "wb") as f:
        f.write(png(width, height, pixels))
    print(f"{args.out}: {width}x{height}, {'blank' if not any(pixels) else 'has content'}")


if __name__ == "__main__":
    main()
