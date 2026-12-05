#!/bin/sh
set -eu
cd "$(dirname "$0")"
./build.sh
i686-w64-mingw32-gcc -Os -Wall -Wextra -Werror -shared -o d3dx9_43.dll MomodoraLoader.c MomodoraLoader.def
