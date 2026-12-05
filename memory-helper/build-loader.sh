#!/bin/sh
set -eu
cd "$(dirname "$0")"
./build.sh

mod_version=$(cat ../VERSION)
version=1.91.9b
checksum=8e1bbc76c71d74fef2fb85db7e7ca8eba13d6a86623c54992b60162db554ffdb
mkdir -p .build
imgui=".build/imgui-$version"
if [ ! -f "$imgui/imgui.cpp" ]; then
    archive=".build/imgui-$version.tar.gz"
    curl -fsSL "https://codeload.github.com/ocornut/imgui/tar.gz/refs/tags/v$version" -o "$archive"
    printf '%s  %s\n' "$checksum" "$archive" | sha256sum -c -
    tar -xzf "$archive" -C .build
fi

i686-w64-mingw32-gcc -Os -Wall -Wextra -Werror -c MomodoraLoader.c -o .build/MomodoraLoader.o
i686-w64-mingw32-g++ -std=c++17 -D_WIN32_WINNT=0x0600 -Os -Wall -Wextra -Werror -Wno-cast-function-type \
    "-DMOMODORA_MOD_VERSION=\"$mod_version\"" -I"$imgui" -I"$imgui/backends" -c MomodoraOverlay.cpp -o .build/MomodoraOverlay.o
i686-w64-mingw32-g++ -std=c++17 -Os -shared -static -static-libgcc -static-libstdc++ \
    -I"$imgui" -I"$imgui/backends" -o d3dx9_43.dll \
    .build/MomodoraLoader.o .build/MomodoraOverlay.o MomodoraLoader.def \
    "$imgui/imgui.cpp" "$imgui/imgui_draw.cpp" "$imgui/imgui_tables.cpp" "$imgui/imgui_widgets.cpp" \
    "$imgui/backends/imgui_impl_dx9.cpp" -ld3d9 -lws2_32 -limm32
