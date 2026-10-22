#!/usr/bin/env bash
# Deploy freshly built artifacts to /mnt/e/pocket_ut (WSL Windows-drive mount).
# Per file: missing -> copy; identical md5 -> skip (DrvFs writes are slow, don't
# rewrite ~40 MB needlessly); different -> back up the old copy to
# backup/<timestamp>/ inside the destination, then overwrite with the new one.
# Idempotent: a rerun with unchanged artifacts skips all four files.
# Usage: deploy_artifacts.sh [src_dir] [dest_dir]
#   defaults: src_dir=images/linux (project root), dest_dir=/mnt/e/pocket_ut
set -euo pipefail

SRC="${1:-images/linux}"
DEST="${2:-/mnt/e/pocket_ut}"
FILES=(BOOT.BIN boot.scr image.ub rootfs.tar.gz)

[ -d "$SRC" ] || { echo "ERROR: source dir not found: $SRC (run from project root or pass src dir)"; exit 1; }
for f in "${FILES[@]}"; do
    [ -f "$SRC/$f" ] || { echo "ERROR: $SRC/$f missing — build and package first"; exit 1; }
done
[ -d "$(dirname "$DEST")" ] || { echo "ERROR: $(dirname "$DEST") not present (is the drive mounted?)"; exit 1; }

mkdir -p "$DEST"
TS="$(date +%Y%m%d-%H%M%S)"
BACKUP=""   # created lazily on the first differing file

for f in "${FILES[@]}"; do
    if [ -f "$DEST/$f" ] && [ "$(md5sum "$SRC/$f" | awk '{print $1}')" = "$(md5sum "$DEST/$f" | awk '{print $1}')" ]; then
        echo "SKIP    $f (identical)"
        continue
    fi
    if [ -f "$DEST/$f" ]; then
        [ -n "$BACKUP" ] || { BACKUP="$DEST/backup/$TS"; mkdir -p "$BACKUP"; }
        cp -p "$DEST/$f" "$BACKUP/$f"
        echo "BACKUP  $f -> ${BACKUP#$DEST/}/$f"
    fi
    cp -f "$SRC/$f" "$DEST/$f"
    echo "DEPLOY  $f"
done

if [ -n "$BACKUP" ]; then echo "Backups: $BACKUP"; else echo "No backups needed."; fi
