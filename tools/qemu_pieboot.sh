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
rm -f "$OUT"/serial*.txt "$OUT/qemu.log"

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

# QEMU's ARM boot path recognizes the Linux arm64 Image header. Wrap the raw
# pieboot binary so the loader starts it at 0x80000 in AArch64: code0 branches
# over the 64-byte header to the pieboot entry.
python3 - "$OUT/pieboot/pieboot.bin" "$OUT/pieboot.img" <<'EOF'
import struct, sys
data = open(sys.argv[1], "rb").read()
hdr = struct.pack("<IIQQQQQQII", 0x14000010, 0xd503201f, 0, len(data) + 64,
                  0, 0, 0, 0, 0x644d5241, 0)
assert len(hdr) == 64
open(sys.argv[2], "wb").write(hdr + data)
EOF
ls -lh "$OUT/pieboot.img"

qemu-system-aarch64 -M raspi3b -cpu cortex-a53 -smp 4 -m 1G \
    -display none -serial "file:$OUT/serial0.txt" -serial "file:$OUT/serial1.txt" \
    -kernel "$OUT/pieboot.img" -initrd "$OUT/xnu.bundle" \
    -append "debug=0x8 serial=3" -no-reboot \
    -d int,guest_errors -D "$OUT/qemu.log" &
QPID=$!
sleep "$SECS"
kill "$QPID" 2>/dev/null || true
wait "$QPID" 2>/dev/null || true

echo "---- serial0"
cat "$OUT/serial0.txt" 2>/dev/null || true
echo "---- serial1"
cat "$OUT/serial1.txt" 2>/dev/null || true
echo "---- qemu.log tail"
tail -50 "$OUT/qemu.log" 2>/dev/null || true

if [ ! -s "$OUT/serial0.txt" ] && [ ! -s "$OUT/serial1.txt" ]; then
    echo "ERROR: no serial output from QEMU" >&2
    exit 1
fi
