#!/usr/bin/env bash
# Older entry point, kept for board Makefiles that still call it. Routes with route.py, then
# fails when the router left more than ALLOW_UNROUTED connections (the DRC is the real gate).
#   scripts/route.sh in.dsn out.ses [max_passes]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
python3 "$HERE/route.py" "$1" "$2" --passes "${3:-100}"
python3 - "$(dirname "$2")/route.json" <<'PY'
import json, os, sys
s = json.load(open(sys.argv[1]))
left, allowed = s.get("unrouted") or 0, int(os.environ.get("ALLOW_UNROUTED", "0"))
if left > allowed:
    sys.exit(f"{left} connection(s) left unrouted (ALLOW_UNROUTED={allowed})")
PY
