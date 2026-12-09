#!/usr/bin/env bash
# Builds the Steam Deck release archive: dist/vitalink-<version>-x86_64.tar.gz
# Bundles PySDL2 and the SDL2 runtime (pysdl2-dll wheel) into vendor/ next to the
# already-vendored pyusb, so the Deck needs nothing beyond its stock Python 3.
set -euo pipefail
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
VERSION=$(sed -n 's/^VERSION = "\(.*\)".*/\1/p' "$HERE/vitalink_app.py")
OUT="${1:-$HERE/../dist}"; mkdir -p "$OUT"; OUT="$(cd "$OUT" && pwd)"
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
STAGE="$WORK/VitaLink-$VERSION"
mkdir -p "$STAGE"
# Tracked files only (a local vitalink.conf edit is fine, untracked conf/logs/state can never ship).
git -C "$HERE" rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "package.sh needs a git checkout" >&2; exit 1; }
git -C "$HERE" ls-files -z -- . | grep -zv -e '^tests/' -e '^package\.sh$' | tar -C "$HERE" --null -T - -cf - | tar -C "$STAGE" -xf -
cp "$HERE/../LICENSE" "$STAGE/LICENSE"; cp "$HERE/../NOTICE" "$STAGE/NOTICE"
python3 -m pip download --quiet --no-deps --only-binary=:all: \
  --platform manylinux2014_x86_64 --python-version 3.11 \
  PySDL2==0.9.17 pysdl2-dll==2.32.10 -d "$WORK/wheels"
for w in "$WORK"/wheels/*.whl; do python3 -m zipfile -e "$w" "$STAGE/vendor/"; done
# Reproducible: fixed order, owner and mtime (SOURCE_DATE_EPOCH, else the HEAD commit time, else 0), no gzip timestamp.
EPOCH="${SOURCE_DATE_EPOCH:-$(git -C "$HERE" log -1 --format=%ct 2>/dev/null || echo 0)}"
tar -C "$WORK" --sort=name --mtime="@$EPOCH" --owner=0 --group=0 --numeric-owner -cf - "VitaLink-$VERSION" | gzip -n -9 > "$OUT/vitalink-$VERSION-x86_64.tar.gz"
echo "$OUT/vitalink-$VERSION-x86_64.tar.gz"
