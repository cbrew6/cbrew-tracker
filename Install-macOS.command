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

. ./scripts/macos-common.sh || exit 1
./scripts/install.sh "$@"
finish_terminal_launch "$?"
