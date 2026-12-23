#!/usr/bin/env bash
# Build a small test program that runs on the clock in place of XNU and shows
# its result on the panel. Needs LLVM on PATH.
#   x04g_regs  the display's registers      x04g_emmc  the eMMC chip's ID
#   x04g_gpt   checksums of the eMMC's partition table
#
#   tools/mk_x04g_test.sh x04g_emmc out/x04g_emmc.bin
#   python tools/mk_x04g_boot.py --shim out/x04g_emmc.bin --stock <boot.bin> --out out/x04g-emmc.img
set -euo pipefail
src=$(dirname "$0")/stub/$1.c
out=$2
shift 2		# the rest are extra compiler flags; -DMOCK builds may use writable data
discard='*(.data*) *(.bss*)'
keep=
case " $* " in *" -DMOCK "*) keep=$discard; discard= ;; esac
clang --target=aarch64-none-elf -mcpu=cortex-a35 -Os -ffreestanding -fno-builtin -fno-stack-protector \
  -mgeneral-regs-only -mstrict-align -Wall -Werror "$@" -c "$src" -o "$out.o"
# The image builder writes two addresses into the last 16 bytes.
cat > "$out.ld" <<LD
SECTIONS {
  . = 0x40080000;
  .all : { *(.text.start) *(.text*) *(.rodata*) $keep . = ALIGN(8); QUAD(0) QUAD(0) }
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) $discard }
}
LD
ld.lld -T "$out.ld" -e 0 -o "$out.elf" "$out.o"
llvm-objcopy -O binary -j .all "$out.elf" "$out"
rm -f "$out.o" "$out.ld"
