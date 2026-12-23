#!/usr/bin/env bash
# Apply every patch in a directory, in order, to a source tree.
# Stops with a non-zero status at the first patch that does not apply, or if
# there are no patches, so CI never builds a partially patched kernel.
#
# Usage: tools/apply_patches.sh <source-tree> <patch-dir>
set -euo pipefail

tree=$1
patch_dir=$(cd "$2" && pwd)

shopt -s nullglob
patches=("$patch_dir"/*.patch)
if [ "${#patches[@]}" -eq 0 ]; then
  echo "::error::no patches found in $patch_dir"
  exit 1
fi

cd "$tree"
for p in "${patches[@]}"; do
  name=$(basename "$p")
  echo "== $name"
  # git apply is atomic: a failing patch leaves the tree untouched.
  if ! git apply "$p"; then
    echo "::error::patch does not apply: $name"
    exit 1
  fi
done
echo "applied ${#patches[@]} patches"
