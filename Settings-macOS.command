#!/bin/bash
cd "$(dirname "$0")" || exit 1
. ./scripts/macos-common.sh
PY=$(find_python) || exit 1
if [ ! -f "$PTCGL_DATA/bin/watch.py" ]; then
    echo "Run Install-macOS.command first."
    exit 1
fi
nohup "$PY" "$PTCGL_DATA/bin/watch.py" --settings --log "$PTCGL_DATA/watcher.log" </dev/null >>"$PTCGL_DATA/watcher-startup.log" 2>&1 &
