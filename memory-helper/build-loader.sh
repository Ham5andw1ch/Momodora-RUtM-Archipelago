#!/bin/sh
# Build the game-side DLL and its matching Memory Bridge.
set -eu
cd "$(dirname "$0")"
exec python3 build_artifacts.py
