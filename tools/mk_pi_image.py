#!/usr/bin/env python3
"""Wrap a raw AArch64 binary in the Linux arm64 Image header QEMU's ARM boot path expects."""
import struct
import sys

data = open(sys.argv[1], "rb").read()
# code0: b +64 (to the payload), code1: nop, text_offset, image_size, flags,
# res2..4, magic "ARM\\x64", res5
hdr = struct.pack("<IIQQQQQQII", 0x14000010, 0xd503201f, 0, len(data) + 64,
                  0, 0, 0, 0, 0x644d5241, 0)
assert len(hdr) == 64
open(sys.argv[2], "wb").write(hdr + data)
print(f"wrote {sys.argv[2]}: {len(data) + 64} bytes")
