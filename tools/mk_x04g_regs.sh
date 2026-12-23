#!/usr/bin/env bash
# Build tools/stub/x04g_regs.c, which prints the display's registers on the
# clock's panel. Use the result as the shim (needs LLVM on PATH):
#   tools/mk_x04g_regs.sh out/x04g_regs.bin
#   python tools/mk_x04g_boot.py --shim out/x04g_regs.bin --stock <boot.bin> --out out/x04g-regs.img
set -euo pipefail
out=$1
src=$(dirname "$0")/stub/x04g_regs.c
clang --target=aarch64-none-elf -mcpu=cortex-a35 -Os -ffreestanding -fno-stack-protector \
  -mgeneral-regs-only -mstrict-align -Wall -Werror -c "$src" -o "$out.o"
# The image builder writes two addresses into the last 16 bytes.
cat > "$out.ld" <<'LD'
SECTIONS {
  . = 0x40080000;
  .all : { *(.text.start) *(.text*) *(.rodata*) . = ALIGN(8); QUAD(0) QUAD(0) }
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.data*) *(.bss*) }
}
LD
ld.lld -T "$out.ld" -e 0 -o "$out.elf" "$out.o"
llvm-objcopy -O binary -j .all "$out.elf" "$out"
rm -f "$out.o" "$out.ld" "$out.elf"
