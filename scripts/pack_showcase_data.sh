#!/bin/sh
# Pack the local data folder for the showcase host. data/ is gitignored.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
OUT=${1:-"$ROOT/showcase-data.tar.gz"}
if [ ! -f "$ROOT/data/golden/saved.json" ]; then
  echo "data/golden/saved.json is missing. Run the local site first." >&2
  exit 1
fi
tar -czf "$OUT" -C "$ROOT/data" .
echo "Wrote $OUT"
ls -lh "$OUT"
