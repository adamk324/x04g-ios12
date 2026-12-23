#!/usr/bin/env python3
"""Backtrace every XNU thread, including blocked ones, over QEMU's gdbstub.

The gdbstub only shows what each CPU is running. When a boot "hangs" in the
idle loop, the interesting thread is a blocked one. This walks the kernel's
global `threads` list and unwinds the state Switch_context() saved.

  qemu-system-aarch64 ... -gdb tcp:127.0.0.1:1234
  python tools/qemu_threads.py --kernel out/kernel.development.bcm2837.unstripped

The guest is halted while reading and resumed on exit. Structure offsets are
for our DEVELOPMENT/BCM2837 build; they were read from the disassembly of
Switch_context and thread_create_internal and need rechecking if struct thread
changes.
"""
import argparse
import bisect
import subprocess

from qemu_gdb import RSP

THREAD_CONTINUATION = 0x88      # thread->continuation
THREAD_THREADS = 0x350          # thread->threads (global list linkage)
THREAD_KSTACKPTR = 0x468        # thread->machine.kstackptr
SS_FP, SS_LR = 0xF0, 0xF8       # saved x29/x30 in the kernel saved state
VA_MIN = 0xFFFFFFF000000000


class Symbols:
    def __init__(self, kernel):
        out = subprocess.check_output(["llvm-nm", "--defined-only", kernel], text=True)
        syms = [(int(p[0], 16), p[2]) for p in map(str.split, out.splitlines())
                if len(p) == 3]
        syms.sort()
        self.addrs = [a for a, _ in syms]
        self.names = [n for _, n in syms]
        self.by_name = {n: a for a, n in syms}

    def __call__(self, addr):
        i = bisect.bisect_right(self.addrs, addr) - 1
        if i < 0:
            return hex(addr)
        return f"{self.names[i]}+{addr - self.addrs[i]:#x}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--kernel", required=True, help="unstripped kernel")
    ap.add_argument("--port", type=int, default=1234)
    ap.add_argument("--depth", type=int, default=24)
    args = ap.parse_args()

    sym = Symbols(args.kernel)
    r = RSP("127.0.0.1", args.port)
    r.cmd("?")
    r.cmd("Hg1")                # CPU 0: the only one with XNU's page tables

    def u64(addr):
        reply = r.cmd(f"m{addr:x},8")
        if len(reply) != 16:
            raise ValueError(f"unreadable {addr:#x}: {reply}")
        return int.from_bytes(bytes.fromhex(reply), "little")

    try:
        head = sym.by_name["_threads"]
        thread, seen = u64(head), set()
        while thread != head and thread not in seen:
            seen.add(thread)
            cont = u64(thread + THREAD_CONTINUATION)
            ss = u64(thread + THREAD_KSTACKPTR)
            print(f"thread {thread:#x} continuation={sym(cont) if cont else 'none'}")
            # With a continuation there is no stack to unwind.
            if ss and not cont:
                fp, lr = u64(ss + SS_FP), u64(ss + SS_LR)
                for _ in range(args.depth):
                    if lr < VA_MIN:
                        break
                    print(f"    {lr:#x} {sym(lr)}")
                    if fp < VA_MIN:
                        break
                    try:
                        fp, lr = u64(fp), u64(fp + 8)
                    except ValueError as exc:
                        print(f"    <{exc}>")
                        break
            thread = u64(thread + THREAD_THREADS)
        print(f"{len(seen)} threads")
    finally:
        r.cmd("D")


if __name__ == "__main__":
    main()
