#!/bin/bash
# Double-click this to install (or repair) the tracker. Nothing to type.
#
# A Pokemon TCG Live update removes the tracker, and the tracker puts itself back. Run this
# again only if it ever tells you it could not.
#
# If macOS refuses to open this file because it "is from an unidentified developer",
# right-click it and choose Open instead of double-clicking. That is a one-off; macOS
# remembers the answer.

cd "$(dirname "$0")" || exit 1

./scripts/install.sh "$@"
RC=$?

if [ -t 0 ] && [ "${TERM_PROGRAM:-}" = Apple_Terminal ]; then
    # Identify our own window while the tty still exists. Never close a group of tabs.
    window_id=$(osascript - "$(tty)" "$RC" 2>/dev/null <<'APPLESCRIPT'
on run argv
    set deviceName to item 1 of argv
    tell application "/System/Applications/Utilities/Terminal.app"
        repeat with w in windows
            repeat with t in tabs of w
                if tty of t is deviceName then
                    if item 2 of argv is not "0" then
                        set selected of t to true
                        set miniaturized of w to false
                        set index of w to 1
                        activate
                    else if (count tabs of w) is 1 then
                        return id of w
                    end if
                    return
                end if
            end repeat
        end repeat
    end tell
end run
APPLESCRIPT
)
    if [[ "$RC" = 0 && "$window_id" =~ ^[0-9]+$ ]]; then
        # Finder's launch command exits the parent shell. A shell someone was
        # already using stays alive, so leave that window alone.
        shell_pid=$PPID
        (
            trap '' HUP
            for attempt in {1..30}; do
                sleep 0.1
                if ! kill -0 "$shell_pid" 2>/dev/null; then
                    osascript - "$window_id" <<'APPLESCRIPT'
on run argv
    set targetID to (item 1 of argv) as integer
    if application "/System/Applications/Utilities/Terminal.app" is running then
        tell application "/System/Applications/Utilities/Terminal.app"
            repeat 10 times
                if not (exists window id targetID) then return
                set w to window id targetID
                if (count tabs of w) is not 1 then return
                if not (busy of (tab 1 of w)) then
                    close w
                    return
                end if
                delay 0.1
            end repeat
        end tell
    end if
end run
APPLESCRIPT
                    break
                fi
            done
        ) </dev/null >/dev/null 2>&1 &
    fi
fi

if [ "$RC" -ne 0 ] && [ -t 0 ]; then
    printf '\nPress return to exit. '
    read -r _
fi
exit "$RC"
