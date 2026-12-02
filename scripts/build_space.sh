#!/usr/bin/env bash
# Make space/ uploadable as one folder: copy the payments_agent package (with its controls
# catalogue and synthetic demo data) next to app.py. The copy is git-ignored; run this again
# after any change under src/ before uploading.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/src/payments_agent"
DEST="$ROOT/space/payments_agent"

[ -f "$SRC/controls.yaml" ] || { echo "missing $SRC/controls.yaml" >&2; exit 1; }
[ -d "$SRC/demo_data" ] || { echo "missing $SRC/demo_data" >&2; exit 1; }

# Nothing compiled goes up: drop caches anywhere under space/ (the app's own modules included).
find "$ROOT/space" -name '__pycache__' -type d -prune -exec rm -rf {} +
find "$ROOT/space" \( -name '*.pyc' -o -name '.DS_Store' \) -type f -delete

rm -rf "$DEST"
mkdir -p "$DEST"
# Only the files git tracks (a new module must be added to git first): never caches, .env files
# or anything else that happens to sit in the working tree.
[ -n "$(cd "$SRC" && git ls-files -- .)" ] || { echo "no tracked files in $SRC" >&2; exit 1; }
(cd "$SRC" && git ls-files -z -- . | COPYFILE_DISABLE=1 tar --null -T - -cf -) \
  | (cd "$DEST" && tar -xf -)

echo "Copied payments_agent into space/ ($(find "$DEST" -type f | wc -l | tr -d ' ') files)."
echo "space/ is ready to upload. It holds no keys: set them as Space secrets."
