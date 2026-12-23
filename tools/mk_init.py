#!/usr/bin/env python3
"""Compile tools/init/init.c into a static arm64 Mach-O for mockfs.

mockfs serves the RAM disk itself as /sbin/launchd, so the output is both the
program and the disk image. Needs clang, ld.lld and llvm-objcopy; no Apple
tools. DEVELOPMENT kernels accept static, unsigned executables.

Usage: python tools/mk_init.py [--out out/init.macho]
"""
import argparse
import os
import shutil
import struct
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = 0x4000               # XNU maps arm64 user segments in 16 KiB pages
BASE = 0x1_0000_0000        # above the 4 GiB __PAGEZERO that arm64 requires
CODE = 0x1000               # file offset of the code, after the load commands

LINKER_SCRIPT = """
ENTRY(_start)
SECTIONS {
  . = %#x;
  .text : { *(.text.start) *(.text*) *(.rodata*) }
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.ARM*) }
  .bad : { *(.data*) *(.bss*) *(COMMON) }
  ASSERT(SIZEOF(.bad) == 0, "init.c must not use writable globals")
}
"""


def run(tool, *args):
    path = shutil.which(tool)       # Windows does not find "ld.lld" by itself
    if not path:
        raise SystemExit(f"{tool} not found on PATH")
    subprocess.check_call([path, *args])


def compile_flat(src):
    with tempfile.TemporaryDirectory() as tmp:
        obj, elf, flat, script = (os.path.join(tmp, n) for n in
                                  ("init.o", "init.elf", "init.bin", "init.ld"))
        with open(script, "w") as f:
            f.write(LINKER_SCRIPT % (BASE + CODE))
        run("clang", "--target=aarch64-none-elf", "-O2", "-Wall", "-Wextra",
            "-Werror", "-ffreestanding", "-fno-stack-protector",
            "-mgeneral-regs-only",
            "-ffixed-x18",      # XNU overwrites x18 on every return to user space
            "-c", src, "-o", obj)
        run("ld.lld", "-T", script, "-o", elf, obj)
        run("llvm-objcopy", "-O", "binary", elf, flat)
        with open(flat, "rb") as f:
            return f.read()


def segment(name, vmaddr, vmsize, fileoff, filesize, prot):
    return struct.pack("<II16sQQQQiiII", 0x19, 72, name.encode(), vmaddr, vmsize,
                       fileoff, filesize, prot, prot, 0, 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", default=os.path.join(HERE, "init", "init.c"))
    ap.add_argument("--out", default="out/init.macho")
    args = ap.parse_args()

    code = compile_flat(args.src)
    size = (CODE + len(code) + PAGE - 1) & ~(PAGE - 1)
    # LC_UNIXTHREAD, ARM_THREAD_STATE64: x0-x28, fp, lr, sp, pc, cpsr, pad.
    # sp = 0 asks the kernel for a default stack.
    state = struct.pack("<32QQII", *([0] * 32), BASE + CODE, 0, 0)
    cmds = [
        segment("__PAGEZERO", 0, BASE, 0, 0, 0),
        segment("__TEXT", BASE, size, 0, size, 5),
        struct.pack("<IIII", 0x5, 16 + len(state), 6, len(state) // 4) + state,
    ]
    body = b"".join(cmds)
    header = struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, len(cmds), len(body),
                         0x1, 0)        # MH_EXECUTE, MH_NOUNDEFS
    image = bytearray(size)
    image[:len(header) + len(body)] = header + body
    image[CODE:CODE + len(code)] = code

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "wb") as f:
        f.write(image)
    print(f"{args.out}: {len(image)} bytes, {len(code)} bytes of code")


if __name__ == "__main__":
    main()
