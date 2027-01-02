#!/bin/bash
cd "$(dirname "$0")" || exit 1
. ./scripts/macos-common.sh || exit 1
echo "Close Pokémon TCG Live and its updater first."
echo "This removes the tracker and keeps your history and preferences."
read -r -p "Uninstall cbrew Tracker? [y/N] " answer
case "$answer" in y|Y) ;; *) finish_terminal_launch 0 ;; esac
./scripts/uninstall-macos.sh
finish_terminal_launch "$?"
