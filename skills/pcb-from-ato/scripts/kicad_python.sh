#!/usr/bin/env bash
# Locate the Python interpreter bundled with KiCad (the one that can `import pcbnew`).
set -euo pipefail
KICAD_APP="${KICAD_APP:-/Applications/KiCad/KiCad.app}"
for p in "$KICAD_APP"/Contents/Frameworks/Python.framework/Versions/*/bin/python3; do
  [ -x "$p" ] && echo "$p" && exit 0
done
echo "KiCad python not found under $KICAD_APP" >&2
exit 1
