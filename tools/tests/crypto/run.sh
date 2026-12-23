#!/usr/bin/env bash
# Test the kernel's crypto functions (patches 0019 and 0020) on a Windows PC by
# comparing them with OpenSSL on random and edge-case input. Needs zig, Python
# and libcrypto-4-x64.dll (Git for Windows ships it in /ucrt64/bin).
#
# Usage: run.sh <patched-xnu-tree> [openssl-dll-dir] [seed]
set -euo pipefail

xnu=$(cd "$1" && pwd)
ssl=${2:-/ucrt64/bin}
seed=${3:-1}
here=$(cd "$(dirname "$0")" && pwd)
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT

cc=$xnu/osfmk/corecrypto
# XNU's machine/limits.h needs kernel headers; the host has its own.
mkdir -p "$out/inc/machine"
echo '#include <limits.h>' > "$out/inc/machine/limits.h"

zig cc -shared -O1 -std=gnu11 -w -Wno-incompatible-function-pointer-types \
  -include "$here/shim.h" -I"$out/inc" -I"$xnu" -I"$xnu/EXTERNAL_HEADERS" -I"$xnu/libkern" \
  -o "$out/kc.dll" "$here/driver.c" "$here/reg.c" "$xnu"/libkern/crypto/bearssl/*.c \
  "$cc"/ccdigest/src/*.c "$cc"/cchmac/src/*.c "$cc"/ccsha1/src/*.c "$cc"/ccsha2/src/*.c \
  "$cc"/cc/src/cc_clear.c "$cc"/cc/src/cc_cmp_safe.c "$cc"/ccn/src/ccn_set.c
python "$here/compare_openssl.py" "$(cygpath -w "$out/kc.dll")" "$(cygpath -w "$ssl")" "$seed"
