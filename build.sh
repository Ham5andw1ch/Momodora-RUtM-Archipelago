#!/bin/sh
# Run the shared build entry point from any working directory.
set -eu

project_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$project_dir/build.py" "$@"
