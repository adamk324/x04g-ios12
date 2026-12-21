#!/usr/bin/env python3
"""Minimal GDB-RSP client for QEMU: break on a kernel symbol and dump args.

Start QEMU halted with a gdbstub, e.g.:
  qemu-system-aarch64 ... -S -gdb tcp::1234
then:
  python qemu_gdb.py --kernel kernel.unstripped --symbol _panic
"""
import argparse
import re
import socket
import subprocess
import time


def csum(payload: str) -> str:
    return "%02x" % (sum(payload.encode()) & 0xff)


class RSP:
    def __init__(self, host, port, timeout=30):
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.s.settimeout(timeout)

    def send(self, payload):
        self.s.sendall(b"$" + payload.encode() + b"#" + csum(payload).encode())
        ack = self.s.recv(1)
        if ack != b"+":
            raise RuntimeError(f"no ack for {payload!r}: {ack!r}")

    def recv(self):
        buf = b""
        while True:
            c = self.s.recv(1)
            if not c:
                raise RuntimeError("connection closed")
            if c == b"$":
                break
        while True:
            c = self.s.recv(1)
            if c == b"#":
                break
            buf += c
        self.s.recv(2)              # checksum
        self.s.sendall(b"+")
        return buf.decode(errors="replace")

    def cmd(self, payload):
        self.send(payload)
        return self.recv()


A64_NAMES = [f"x{i}" for i in range(31)] + ["sp", "pc", "cpsr"]


def parse_g(packet):
    """g returns hex-encoded registers in gdb aarch64 order."""
    data = bytes.fromhex(packet)
    regs = {}
    off = 0
    for name in A64_NAMES:
        size = 4 if name == "cpsr" else 8
        regs[name] = int.from_bytes(data[off:off + size], "little")
        off += size
    return regs


def resolve(kernel, symbol):
    out = subprocess.check_output(["llvm-nm", "--defined-only", kernel], text=True)
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[2] == symbol:
            return int(parts[0], 16)
    raise SystemExit(f"symbol {symbol} not found")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kernel", required=True)
    ap.add_argument("--symbol", default="_panic")
    ap.add_argument("--port", type=int, default=1234)
    ap.add_argument("--mem", default="", help="extra addresses to read (comma-separated hex)")
    ap.add_argument("--phys-base", type=lambda s: int(s, 0), default=None)
    ap.add_argument("--virt-base", type=lambda s: int(s, 0), default=None)
    ap.add_argument("--break-addr", type=lambda s: int(s, 0), default=None,
                    help="raw address to break at (overrides --symbol)")
    ap.add_argument("--hw", action="store_true", help="use a hardware breakpoint (Z1)")
    args = ap.parse_args()

    if args.break_addr is not None:
        addr = args.break_addr
        args.symbol = f"@{addr:#x}"
    else:
        addr = resolve(args.kernel, args.symbol)
    print(f"{args.symbol} = va 0x{addr:x}")
    if args.phys_base is not None and args.virt_base is not None:
        addr = args.phys_base + (addr - args.virt_base)
        print(f"{args.symbol} = pa 0x{addr:x} (breakpoint)")
    r = RSP("127.0.0.1", args.port)

    print("status:", r.cmd("?"))
    print("threads:", r.cmd("Hc-1"))     # all threads
    print("break:", r.cmd(f"Z{1 if args.hw else 0},{addr:x},4"))
    r.send("c")
    stop = r.recv()
    print("stopped:", stop)

    regs = parse_g(r.cmd("g"))
    for n in ("x0", "x1", "x2", "x3", "x4", "x5", "x29", "x30", "sp", "pc", "cpsr"):
        print(f"  {n:>4} = 0x{regs[n]:016x}")

    def mem_read(a, ln):
        return bytes.fromhex(r.cmd(f"m{a:x},{ln:x}"))

    def read_cstr(a, ln=200):
        data = mem_read(a, ln)
        return data.split(b"\0")[0].decode("utf-8", "replace")

    for reg in ("x0", "x1", "x2", "x3"):
        try:
            print(f"  [{reg}] {read_cstr(regs[reg])!r}")
        except Exception as exc:
            print(f"  [{reg}] <unreadable: {exc}>")

    for a in [x for x in args.mem.split(",") if x]:
        a = int(a, 16)
        print(f"  mem 0x{a:x}: {mem_read(a, 64).hex()}")

    r.cmd("D")


if __name__ == "__main__":
    main()
