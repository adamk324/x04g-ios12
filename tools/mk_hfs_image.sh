#!/usr/bin/env bash
# Create small raw HFS+ volumes for tools/init/init.c. macOS only: hdiutil
# writes them, so they are independent of the kernel code they test.
#
# /sbin/launchd is a placeholder. tools/set_init.py replaces it with the
# output of tools/mk_init.py, so changing the program needs no new image.
#
# Usage: tools/mk_hfs_image.sh <output-dir>
set -euo pipefail

out=$1
mkdir -p "$out"
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT

mkdir -p "$root"/{sbin,dev,etc,many,a/b/c/d}
python3 - "$root" <<'PY'
import sys
root = sys.argv[1]

def put(path, data):
    with open(root + path, "wb") as f:
        f.write(data)

# 64 KiB, each 512-byte sector numbered so set_init.py can check the layout.
put("/sbin/launchd", b"".join(b"X04G-INIT-PLACEHOLDER %04d\n" % i + b"\0" * (512 - 27) for i in range(128)))
put("/etc/motd", b"hello from HFS+\n")
put("/a/b/c/d/deep", b"deep\n")
put("/big.bin", bytes((i * 7 + (i >> 8) + (i >> 16)) & 0xff for i in range(1024 * 1024 + 123)))
for i in range(300):
    put("/many/file%03d" % i, b"file%03d\n" % i)
PY
chmod 755 "$root/sbin/launchd"
ln -s /etc/motd "$root/link"

for fs in "HFS+" "Journaled HFS+"; do
  name=hfs-test; [ "$fs" = "HFS+" ] || name=hfs-test-journaled
  hdiutil create -size 16m -layout NONE -fs "$fs" -volname X04GTest \
    -srcfolder "$root" -format UDTO -ov "$out/$name"
  mv "$out/$name.cdr" "$out/$name.img"
  # The volume header is 1024 bytes in and starts with "H+".
  sig=$(dd if="$out/$name.img" bs=1 skip=1024 count=2 2>/dev/null)
  [ "$sig" = "H+" ] || { echo "::error::$name.img is not a bare HFS+ volume (signature '$sig')"; exit 1; }
  ls -l "$out/$name.img"
done
