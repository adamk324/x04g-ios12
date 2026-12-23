#!/usr/bin/env python3
"""Make a copy of a built MT8167 kernel that draws its boot progress on the panel.

The clock has no serial port, and XNU's console starts late. This redirects
chosen calls in the kernel binary through tools/stub/trace.c (see there for what
the screen shows), so no kernel rebuild is needed. The result is a normal kernel
file for mk_x04g_boot.py or xnu4903_image.py --machine virt.

  python tools/xnu_trace.py --board clock --out out/kernel.trace.clock

Needs LLVM (clang, ld.lld, llvm-nm, llvm-objdump, llvm-objcopy).
"""
import argparse
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from xnu4903_image import parse_macho, SZ_2M

# phys_base must match the image builder's; it is checked by eye in its output.
BOARDS = {"clock": dict(phys_base=0x40200000, fb=0x7F2C0000),
          "virt": dict(phys_base=0x50000000, fb=0x7FE00000)}

# (function, callee, which call to it): the bar is drawn before that call.
CHECKPOINTS = [
    ("arm_init", "cpu_data_init", 0),
    ("arm_init", "PE_init_platform", 0),
    ("arm_init", "ml_parse_cpu_topology", 0),
    ("arm_init", "cpu_bootstrap", 0),
    ("arm_init", "cpu_init", 0),
    ("arm_init", "arm_vm_init", 0),
    ("arm_init", "PE_consistent_debug_inherit", 0),     # SErrors now unmasked
    ("arm_init", "PE_init_kprintf", 0),
    ("arm_init", "PE_create_console", 0),
    ("initialize_screen", "gc_enable", 1),     # mapped; this clears the screen
    ("arm_init", "PE_init_printf", 0),
    ("arm_init", "cpu_machine_idle_init", 0),
    ("cpu_machine_idle_init", "clean_dcache", 0),
    ("arm_init", "PE_init_platform", 1),
    ("pe_arm_init_interrupts", "pe_arm_get_soc_base_phys", 0),
    ("pe_arm_init_interrupts", "ml_io_map", 0),
    ("pe_arm_init_interrupts", "ml_gic_init", 0),
    ("ml_gic_init", "kprintf", 0),             # all GIC registers written
    ("pe_arm_init_interrupts", "ml_init_timebase", 0),
    ("arm_init", "cpu_timebase_init", 0),
    ("arm_init", "fiq_context_bootstrap", 0),
    ("arm_init", "early_random", 0),
    ("arm_init", "machine_startup", 0),
    ("machine_startup", "kernel_bootstrap", 0),
    ("kernel_bootstrap", "printf", 0),
    ("kernel_bootstrap", "vm_mem_bootstrap", 0),
    ("kernel_bootstrap", "vm_mem_init", 0),
    ("kernel_bootstrap", "oslog_init", 0),
    ("kernel_bootstrap", "console_init", 0),
    ("kernel_bootstrap", "sched_init", 0),
    ("kernel_bootstrap", "ipc_bootstrap", 0),
    ("kernel_bootstrap", "mac_policy_init", 0),
    ("kernel_bootstrap", "machine_init", 0),
    ("kernel_bootstrap", "clock_init", 0),
    ("kernel_bootstrap", "task_init", 0),
    ("kernel_bootstrap", "kernel_thread_create", 0),
    ("kernel_bootstrap", "load_context", 0),
]
# Function entries. An event shows three registers; the IRQ one is just a bar.
EVENTS = [("sleh_synchronous", "mov w0, #0; mrs x3, elr_el1"),            # esr, far, pc
          ("sleh_serror", "mov w0, #1; mrs x3, elr_el1"),
          ("panic", "mov x1, x0; mov w0, #2; ldr x2, [sp, #200]; mov x3, xzr")]  # fmt, caller
IRQ_ROW = 48
VINFO_BASEADDR = 16     # offsetof(struct vc_info, v_baseaddr)


def tool(name):
    path = shutil.which(name) or shutil.which(name, path=r"C:\Program Files\LLVM\bin")
    if not path:
        raise SystemExit(f"{name} not found: install LLVM")
    return path


def run(name, *args):
    r = subprocess.run([tool(name), *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"{name} failed:\n{r.stderr}")
    return r.stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--kernel", default="out/kernel.development.mt8167.unstripped")
    ap.add_argument("--board", choices=BOARDS, default="clock")
    ap.add_argument("--out", required=True)
    ap.add_argument("--stop-at", type=int, default=999, metavar="N",
                    help="freeze after drawing bar N, to test the trace itself")
    args = ap.parse_args()
    board = BOARDS[args.board]

    data, segs, _ = parse_macho(args.kernel)
    data = bytearray(data)
    virt_base = min(s["vmaddr"] for s in segs) & ~(SZ_2M - 1)
    text = next(s for s in segs if s["name"] == "__TEXT_EXEC")

    def off(va):
        if not text["vmaddr"] <= va < text["vmaddr"] + text["filesize"]:
            raise SystemExit(f"0x{va:x} is not in __TEXT_EXEC")
        return va - text["vmaddr"] + text["fileoff"]

    syms = {}
    for line in run("llvm-nm", args.kernel).splitlines():
        m = re.match(r"([0-9a-f]{16}) \w _(\S+)$", line)
        if m:
            syms[m[2]] = int(m[1], 16)

    # The zero padding at the end of the executable segment.
    end = text["fileoff"] + text["filesize"]
    start = end
    while data[start - 1] == 0:
        start -= 1
    cave = text["vmaddr"] + ((start - text["fileoff"] + 0x4F) & ~0xF)
    room = text["vmaddr"] + text["filesize"] - cave

    funcs = sorted({f for f, _, _ in CHECKPOINTS})
    dis = run("llvm-objdump", "-d", "--no-show-raw-insn",
              "--disassemble-symbols=" + ",".join("_" + f for f in funcs), args.kernel)
    calls, func = {}, None
    for line in dis.splitlines():
        m = re.match(r"[0-9a-f]+ <_(\S+)>:", line)
        if m:
            func = m[1]
        m = re.match(r"([0-9a-f]+):\s+bl\s+0x([0-9a-f]+) <_(\S+)>", line)
        if m:
            calls.setdefault((func, m[3]), []).append(int(m[1], 16))

    # x16/x17 are free at a call, so a thunk may use them; everything else is kept.
    asm = [".text", ".global save_call", "save_call:",
           "stp x29, x30, [sp, #-192]!"]
    regs = [f"x{i}" for i in range(19)] + ["x30"]
    save = [f"stp {a}, {b}, [sp, #{16 + 16 * i}]"
            for i, (a, b) in enumerate(zip(regs[0::2], regs[1::2]))]
    asm += save + ["mrs x9, nzcv", "str x9, [sp, #176]", "blr x17"]
    asm += ["ldr x9, [sp, #176]", "msr nzcv, x9"] + [s.replace("stp", "ldp") for s in save]
    asm += ["ldp x29, x30, [sp], #192", "ret"]
    patches = []

    def thunk(name, setup, target, first=()):
        asm.extend([f"{name}:", "stp x29, x30, [sp, #-16]!", f"adr x17, {name}_do",
                    "bl save_call", "ldp x29, x30, [sp], #16", *first, f"b {target}",
                    f"{name}_do:", setup])

    for n, (func, callee, which) in enumerate(CHECKPOINTS):
        sites = calls.get((func, callee), [])
        if which >= len(sites):
            raise SystemExit(f"{func}: call {which} to {callee} not found")
        thunk(f"cp{n}", f"mov w0, #{n}", f"k_{callee}")
        asm.append("b trace_checkpoint")
        patches.append((sites[which], f"cp{n}", 0x94000000))
    for func, setup in EVENTS + [("sleh_irq", None)]:
        insn, = struct.unpack_from("<I", data, off(syms[func]))
        if insn & 0xFFC003FF != 0xD10003FF:     # sub sp, sp, #imm: safe to move
            raise SystemExit(f"{func}: unexpected first instruction 0x{insn:08x}")
        thunk(f"ev_{func}", setup or f"mov w0, #{IRQ_ROW}", f"k_{func} + 4", [f".inst 0x{insn:08x}"])
        asm.append("b trace_event" if setup else "b trace_checkpoint")
        patches.append((syms[func], f"ev_{func}", 0x14000000))

    with tempfile.TemporaryDirectory() as tmp:
        p = lambda n: os.path.join(tmp, n)
        with open(p("thunks.s"), "w") as f:
            f.write("\n".join(l for part in asm for l in part.split("; ")) + "\n")
        flags = ["--target=aarch64-none-elf", "-mcpu=cortex-a35", "-c"]
        run("clang", *flags, p("thunks.s"), "-o", p("thunks.o"))
        run("clang", *flags, "-Os", "-ffreestanding", "-fno-builtin", "-mgeneral-regs-only",
            "-mstrict-align", "-fno-stack-protector", "-Wall", "-Werror",
            f"-DPHYS_BASE=0x{board['phys_base']:x}UL", f"-DVIRT_BASE=0x{virt_base:x}UL",
            f"-DFB=0x{board['fb']:x}UL", f"-DSTOP_AT={args.stop_at}", "-DWIDTH=480", "-DHEIGHT=800",
            os.path.join(HERE, "stub", "trace.c"), "-o", p("trace.o"))
        with open(p("trace.ld"), "w") as f:
            f.write(f"SECTIONS {{ . = 0x{cave:x}; .all : {{ *(.text*) *(.rodata*) }}\n"
                    "/DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.data*) *(.bss*) }\n"
                    "ASSERT(SIZEOF(.all) > 0, \"empty\") }\n")
        names = {c for _, c, _ in CHECKPOINTS} | {f for f, _ in EVENTS} | {"sleh_irq", "const_boot_args"}
        run("ld.lld", "-T", p("trace.ld"), "--entry=0",
            *[f"--defsym=k_{n}=0x{syms[n]:x}" for n in sorted(names)],
            f"--defsym=vinfo_baseaddr=0x{syms['vinfo'] + VINFO_BASEADDR:x}",
            p("thunks.o"), p("trace.o"), "-o", p("trace.elf"))
        run("llvm-objcopy", "-O", "binary", "-j", ".all", p("trace.elf"), p("trace.bin"))
        code = open(p("trace.bin"), "rb").read()
        new = {m[2]: int(m[1], 16) for m in
               re.finditer(r"([0-9a-f]{16}) \w (\S+)", run("llvm-nm", p("trace.elf")))}

    if len(code) > room:
        raise SystemExit(f"trace code is {len(code)} bytes, only {room} free")
    data[off(cave):off(cave) + len(code)] = code
    for site, name, opcode in patches:
        struct.pack_into("<I", data, off(site), opcode | ((new[name] - site) >> 2 & 0x3FFFFFF))
    with open(args.out, "wb") as f:
        f.write(data)

    for n, (func, callee, _) in enumerate(CHECKPOINTS):
        print(f"bar {n:2}: {func} -> {callee}")
    print(f"bar {IRQ_ROW}: first interrupt")
    print(f"{args.out}: {len(code)} of {room} spare bytes used at 0x{cave:x}")


if __name__ == "__main__":
    main()
