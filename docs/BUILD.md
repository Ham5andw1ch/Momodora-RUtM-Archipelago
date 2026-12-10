# Build guide

Run the commands from the repository root. CMake generates the build graph
and Ninja runs it. Both presets use the same commands on Linux and Windows.

## Presets and targets

| Preset | Requirements | Output |
| --- | --- | --- |
| `release` | CMake 3.24+, Ninja, Python 3, Mono `mcs` or `csc`, and i686 MinGW-w64 C and C++ compilers | Memory Bridge, startup DLL, `momo4.apworld`, and the player ZIP |
| `bridge` | CMake 3.24+, Ninja, and Mono `mcs` or `csc` | Memory Bridge only |

```sh
cmake --preset release
cmake --build --preset release
ctest --preset release
```

The `release` preset configures a 32-bit Windows DLL on either host.
It verifies the pinned Dear ImGui archive and caches the extracted source
in `out/build/release/`. On later builds, Ninja recompiles affected files.
The `bridge` preset uses `out/build/bridge/` and can build without Python,
MinGW, or the Dear ImGui download.

Use `--target NAME` to build one or more targets. For example:

```sh
cmake --build --preset release --target startup-dll memory-bridge
```

| Target | What it builds |
| --- | --- |
| `memory-bridge` | `memory-helper/out/MomodoraBridge/Momodora.MemoryHost.exe` |
| `startup-dll` | `memory-helper/out/d3dx9_43.dll`, including Dear ImGui |
| `apworld` | `python-client/out/momo4.apworld`, including the Memory Bridge |
| `release` | `out/MomodoraAP.zip`, containing the APWorld, DLL, Memory Bridge, install guide, and license |
| `clean` | Removes generated build outputs for the selected preset |

`release` is the default build target for the release preset.
`memory-bridge` is the only project build target in the bridge preset.
Both presets write the bridge to the same path by default. Set
`MOMODORA_NATIVE_OUTPUT` to give separate build trees independent outputs.

## Command flags

| Flag | Used with | Effect |
| --- | --- | --- |
| `--list-presets` | `cmake` | Lists available configure presets. |
| `--preset NAME` | `cmake`, `cmake --build`, `ctest` | Selects the configure, build, or test preset. Only `release` defines a test preset. |
| `--build` | `cmake` | Builds an existing configured tree. |
| `--target NAME [NAME ...]` | `cmake --build` | Selects specific targets. Use `clean` to remove compiled outputs and generated archives. |
| `--clean-first` | `cmake --build` | Cleans the selected build tree before building. |
| `--parallel N` | `cmake --build` | Limits Ninja to `N` simultaneous jobs. |
| `--verbose` | `cmake --build` | Prints the compiler, linker, and packaging commands. |
| `-B DIR` | `cmake --preset NAME` | Uses a custom build directory. Follow with `cmake --build DIR` for that tree. |
| `-DNAME=VALUE` | `cmake --preset NAME` | Sets a cache option at configure time. Options persist in that build tree. |

For a clean rebuild:

```sh
cmake --build --preset release --clean-first
```

To preview cleanup, run `ninja -C out/build/release -n -v -t clean`.
Ninja's `-C` selects the build directory, `-n` previews the operation,
`-v` lists the affected paths, and `-t clean` selects the clean tool.
A normal clean retains the CMake cache and downloaded Dear ImGui source.
Installed game and Archipelago files are outside the build targets.

## Configuration flags

Set these with `-D` when you configure. Relative defaults in this table
are shown from the repository root. Use absolute paths for overrides.

| Cache variable | Default | Effect |
| --- | --- | --- |
| `MOMODORA_BUILD_DLL` | `ON` for `release`, `OFF` for `bridge` | Enables the DLL, APWorld, and release ZIP targets. Use the bridge preset for a managed-only build. |
| `MOMODORA_NATIVE_OUTPUT` | `memory-helper/out/` | Destination for the DLL and the `MomodoraBridge/` executable folder. |
| `MOMODORA_APWORLD_OUTPUT` | `python-client/out/momo4.apworld` | Path to the standalone APWorld. Keep the filename `momo4.apworld` for Archipelago installation. |
| `MOMODORA_RELEASE_OUTPUT` | `out/MomodoraAP.zip` | Path to the player ZIP. Use a different path from the APWorld. |
| `MOMODORA_IMGUI_ARCHIVE` | Empty, download from the pinned URL | Uses a local copy of the pinned Dear ImGui archive and checks the same SHA-256. |
| `MOMODORA_MCS` | Finds `mcs` on the host | Overrides the Mono compiler executable. |
| `MOMODORA_CSC` | Finds `csc` if `mcs` is unavailable | Overrides the fallback C# compiler. Set `MOMODORA_MCS=OFF` to select the fallback when both compilers are available. |
| `Python3_EXECUTABLE` | Host interpreter found by CMake | Selects the Python interpreter used for packaging and test discovery. |
| `CMAKE_C_COMPILER`, `CMAKE_CXX_COMPILER` | i686 MinGW-w64 GCC and G++ | Override native compiler paths on a fresh release build tree. The toolchain checks the target triplet with `-dumpmachine`. |

Example with a custom release path:

```sh
cmake --preset release "-DMOMODORA_RELEASE_OUTPUT=/absolute/path/MomodoraAP.zip"
cmake --build --preset release
```

## Flags used inside the build

The [native targets](../memory-helper/CMakeLists.txt) set these options.
They are maintained with the build rather than passed to the preset commands.

| Compiler or tool | Flag | Effect |
| --- | --- | --- |
| MinGW GCC/G++ | `-std=c++17` | Keeps the C++ sources in the same language mode as the original Windows DLL build. |
| MinGW GCC/G++ | `-Os` | Optimizes the DLL and Dear ImGui objects for size. |
| MinGW GCC/G++ | `-Wall`, `-Wextra`, `-Werror` | Enables the project's warning sets and treats warnings in project-owned native sources as build failures. |
| MinGW G++ | `-Wno-cast-function-type` | Allows the overlay's casts from dynamically resolved function pointers. |
| MinGW G++ | `_WIN32_WINNT=0x0600` | Exposes the Win32 declarations used by the overlay. |
| MinGW GCC/G++ | `MOMODORA_MOD_VERSION` | Compiles the version from `VERSION` into the startup toast. |
| MinGW linker | `-static`, `-static-libgcc`, `-static-libstdc++` | Links runtime libraries statically where available. The DLL still imports Windows system libraries. |
| Mono `mcs` | `-sdk:4.6` | Uses the .NET Framework 4.6 reference API. |
| `mcs` and `csc` | `-target:exe` / `/target:exe` | Outputs a console executable. |
| `mcs` and `csc` | `-warnaserror` / `/warnaserror` | Treats compiler warnings as build errors. |
| `mcs` and `csc` | `-resource:PATH,Momodora.Version` / `/resource:PATH,Momodora.Version` | Embeds the shared release version for the bridge handshake. |
| `mcs` and `csc` | `-out:PATH` / `/out:PATH` | Chooses the executable output path. |
| `csc` | `/nologo` | Hides the compiler banner. |
| CMake | `-E make_directory PATH` | Creates the managed output directory before calling the compiler. |
| Python | `-m unittest discover -s python-client -p "test_*.py"` | Runs the unit test module, discovers tests under `python-client`, and selects files matching `test_*.py`. |

The [archive rules](../python-client/CMakeLists.txt) call the Python packager
with the following arguments. Starting a packager subcommand directly
requires the relevant binaries to have been built already.

| Argument | Effect |
| --- | --- |
| `apworld` | Writes the standalone world archive. |
| `release` | Writes the player ZIP from the completed APWorld and Windows binaries. |
| `--output PATH` | Sets the destination archive for either subcommand. |
| `--host PATH` | Points to the compiled `Momodora.MemoryHost.exe` in both subcommands. |
| `--apworld PATH` | Points to the completed APWorld for the `release` subcommand. |
| `--loader PATH` | Points to the compiled `d3dx9_43.dll` for the `release` subcommand. |

The packager also supports `-h` and `--help` for the main command and each
subcommand.
