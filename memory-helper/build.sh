#!/bin/sh
# Build the managed Memory Bridge without rebuilding the native DLL.
set -eu
cd "$(dirname "$0")"
exec python3 build_artifacts.py --host-only
