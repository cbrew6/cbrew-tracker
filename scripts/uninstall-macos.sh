#!/bin/bash
#
# Remove the tracker from the game and stop the watcher (macOS).
#
#     scripts/uninstall-macos.sh
#
# Your match data in ~/.ptcgl-tracker is untouched. Only the tracker itself is removed.

set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
. "$HERE/macos-common.sh"

PY=$(find_python) || exit 1

DATA=""
if [ -f "$PTCGL_DATA/install.json" ]; then
    DATA=$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8-sig")).get("game_data") or "")' "$PTCGL_DATA/install.json" 2>/dev/null || true)
fi
if [ -z "$DATA" ] || [ ! -d "$DATA" ]; then
    DATA=$(find_game_data "" || true)
fi

if [ -d "$DATA" ]; then
    "$PY" "$HERE/modinstall.py" --preflight "$DATA"
fi
"$HERE/install-watcher-macos.sh" --stop
if [ -d "$DATA" ]; then
    "$PY" "$HERE/modinstall.py" --remove "$DATA"
fi
"$PY" "$HERE/deploy.py" --clean
echo "Done. History, preferences and desktop runtime remain in $PTCGL_DATA."
echo "Reinstall the game from its publisher to restore the original signature."
