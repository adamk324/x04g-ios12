#!/bin/bash
# Boot a built XNU Mach-O in QEMU raspi3b using pieboot as the loader.
# macOS/Linux host with clang, lld, llvm-objcopy and qemu-system-aarch64.
#
# Usage: qemu_pieboot.sh <kernel-macho> [outdir] [seconds]
set -euo pipefail

KERNEL="$1"
OUT="${2:-out/qemu}"
SECS="${3:-25}"

mkdir -p "$OUT"
rm -f "$OUT/serial.txt" "$OUT/qemu.log"

if [ ! -d "$OUT/pieboot" ]; then
    git clone --depth 1 https://github.com/blueberrypieos/pieboot "$OUT/pieboot"
fi

# XNU 4903's boot_args uses a 256-byte command line (pieboot targets newer XNU).
python3 - "$OUT/pieboot/boot_args.h" <<'EOF'
import sys
p = sys.argv[1]
s = open(p).read()
s = s.replace("#define BOOT_LINE_LENGTH    1024", "#define BOOT_LINE_LENGTH    256")
s = s.replace("== 1136", "== 368")
open(p, "w").write(s)
EOF
grep -n "BOOT_LINE_LENGTH\|bootFlags" "$OUT/pieboot/boot_args.h"

make -C "$OUT/pieboot" CC=clang LD=ld.lld OBJCOPY=llvm-objcopy
python3 "$OUT/pieboot/mkbundle.py" -o "$OUT/xnu.bundle" -k "$KERNEL" \
    -a "debug=0x8 serial=3"
ls -lh "$OUT/pieboot/pieboot.bin" "$OUT/xnu.bundle"

qemu-system-aarch64 -M raspi3b -cpu cortex-a53 -smp 4 -m 1G \
    -display none -serial "file:$OUT/serial.txt" \
    -kernel "$OUT/pieboot/pieboot.bin" -initrd "$OUT/xnu.bundle" \
    -append "debug=0x8 serial=3" -no-reboot \
    -d int,guest_errors -D "$OUT/qemu.log" &
QPID=$!
sleep "$SECS"
kill "$QPID" 2>/dev/null || true
wait "$QPID" 2>/dev/null || true

echo "---- serial"
cat "$OUT/serial.txt" 2>/dev/null || true
echo "---- qemu.log tail"
tail -50 "$OUT/qemu.log" 2>/dev/null || true

if [ ! -s "$OUT/serial.txt" ]; then
    echo "ERROR: no serial output from QEMU" >&2
    exit 1
fi
