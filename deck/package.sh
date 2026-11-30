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
tar -C "$HERE" --exclude=__pycache__ --exclude=tests --exclude=package.sh -cf - . | tar -C "$STAGE" -xf -
python3 -m pip download --quiet --no-deps --only-binary=:all: \
  --platform manylinux2014_x86_64 --python-version 3.11 \
  PySDL2==0.9.17 pysdl2-dll==2.32.10 -d "$WORK/wheels"
for w in "$WORK"/wheels/*.whl; do python3 -m zipfile -e "$w" "$STAGE/vendor/"; done
tar -C "$WORK" -czf "$OUT/vitalink-$VERSION-x86_64.tar.gz" "VitaLink-$VERSION"
echo "$OUT/vitalink-$VERSION-x86_64.tar.gz"
