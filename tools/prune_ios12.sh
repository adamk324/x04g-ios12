#!/bin/bash
# Copy an iOS 12 root volume into a smaller HFS+ image, excluding resources
# that are not needed for a minimal bring-up. macOS only (hdiutil, rsync).
#
# Usage: prune_ios12.sh <mounted-src-volume> <image-prefix>
set -euo pipefail

SRC="$1"
IMG="$2"
SPARSE="$IMG.sparseimage"

rm -f "$SPARSE"
hdiutil create -size 4g -fs HFS+ -volname PrunedRoot -type SPARSE "$SPARSE" >/dev/null
MNT=$(hdiutil attach "$SPARSE" | awk -F'\t' '/Apple_HFS/{print $3; exit}')
if [ -z "${MNT:-}" ]; then
    echo "failed to mount $SPARSE"
    exit 1
fi
echo "mounted $MNT"

# First-match rsync rules: keep English/Base localizations, drop the rest.
rsync -aH \
    --exclude='/.fseventsd' \
    --exclude='/.Trashes' \
    --exclude='/.ba' \
    --exclude='/.mb' \
    --exclude='/.file' \
    --exclude='/.HFS*' \
    --exclude='/.Spotlight*' \
    --exclude='/.DocumentRevisions*' \
    --exclude='Applications/' \
    --exclude='System/Library/LinguisticData/' \
    --exclude='System/Library/PreinstalledAssets/' \
    --exclude='System/Library/PreinstalledAssetsV2/' \
    --exclude='System/Library/Fonts/' \
    --include='en.lproj/' \
    --include='en_US.lproj/' \
    --include='Base.lproj/' \
    --exclude='*.lproj/' \
    "$SRC"/ "$MNT"/

echo "---- pruned size"
du -sh "$MNT"
du -sx "$MNT"
echo "---- major trees"
du -sh "$MNT"/System "$MNT"/usr "$MNT"/private 2>/dev/null || true
echo "---- sparse image bytes"
ls -lh "$SPARSE"

hdiutil detach -force "$MNT" || true
