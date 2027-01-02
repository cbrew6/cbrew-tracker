#!/bin/bash
#
# Install the tracker into the game (macOS).
#
#     scripts/install-macos.sh [--game-path /Applications/...]
#
# The tracker loads as one of the game's own managed assemblies, registered in Unity's
# RuntimeInitializeOnLoads manifest. No BepInEx, no Doorstop: nothing here replaces or
# proxies a library, so there is no injector for macOS to object to. What there *is* on
# this platform, and is not on Windows, is a code signature over the whole bundle - see
# modinstall.reseal() for why that has to be put back and what happens if it is not.
#
# Idempotent - safe to re-run. After a game update the watcher normally puts the tracker
# back on its own; re-running this is the answer when it cannot.

set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
. "$HERE/macos-common.sh"

BUILD="$ROOT/mod/build"

RECEIPT="$PTCGL_DATA/install.json"

GAME_HINT=""
while [ $# -gt 0 ]; do
    case "$1" in
        --game-path) GAME_HINT="${2:-}"; shift 2 ;;
        *) shift ;;
    esac
done

PY=$(find_python) || exit 1

if [ -z "$GAME_HINT" ] && [ -f "$RECEIPT" ]; then
    GAME_HINT=$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1])).get("game_data",""))' "$RECEIPT" 2>/dev/null || true)
fi
# --- find the game --------------------------------------------------------------------
DATA=$(find_game_data "$GAME_HINT" || echo "-")
if [ ! -f "$BUILD/CbrewTracker.dll" ]; then
    fail "The tracker was not built. Run Install-macOS.command rather than this script directly."
    exit 1
fi

"$PY" "$HERE/deploy.py" --verify
"$PY" "$HERE/gui_runtime.py"
step "Review tracker settings. Setup waits for the game and updater to close."
step "Signing changes can trigger Keychain prompts. Only allow access if you trust this game."
"$PY" "$HERE/desktop.py" --setup "$DATA" || { fail "Setup cancelled or unavailable."; exit 1; }
DATA=$("$PY" -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["game_data"])' "$PTCGL_DATA/setup-pending.json")
detail "Game data: $DATA"
"$PY" "$HERE/modinstall.py" --preflight "$DATA"
"$HERE/install-watcher-macos.sh" --stop
"$PY" "$HERE/deploy.py" --install "$DATA" || { fail "Installation or signing failed. Check the game and retry."; exit 1; }
step "Tracker files installed. Verifying startup."
