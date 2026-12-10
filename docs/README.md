# Momodora RUtM Archipelago

Momodora RUtM Archipelago connects Momodora: Reverie Under the Moonlight **1.07** to an Archipelago room. The Python client runs natively on Linux or Windows. The Memory Bridge and DirectX startup proxy are Windows binaries for the game, including when it runs through Wine or Steam Proton.

## Play

Install the `momo4.apworld` file from the release ZIP with **Install APWorld** in the Archipelago Launcher, then restart the Launcher. Install the proxy and bridge beside the game executable as described in the [installation guide](INSTALL.md). For client commands, sync behavior, and troubleshooting, see the [Python client guide](CLIENT.md).

## Build

From the repository root on Linux or Windows, run:

```sh
cmake --preset release
cmake --build --preset release
ctest --preset release
```

Install CMake 3.24 or later, Ninja, Python 3, a C# compiler (`mcs` or
`csc`), and 32-bit i686 MinGW-w64 C and C++ compilers. The release preset
fetches and verifies Dear ImGui at configure time. See the
[build guide](BUILD.md) for presets, targets, configuration flags, and
clean builds.

The build produces:

- `python-client/out/momo4.apworld` with the [local APWorld](../apworld/momo4),
  Launcher client, and tracker assets.
- `memory-helper/out/d3dx9_43.dll` and
  `memory-helper/out/MomodoraBridge/Momodora.MemoryHost.exe` for the game.
- `out/MomodoraAP.zip`, the player download with the APWorld, Windows binaries,
  install guide, and notices.

The Linux build targets the same Windows game binaries used under Wine or
Proton. The Python Launcher client runs on the host.

## Tests

Run the Python tests from the root:

```sh
python3 -m unittest discover -s python-client -p 'test_*.py'
```

## Project guides

- [Build guide](BUILD.md) for all build options and outputs.
- [Codebase map](CODEBASE.md): runtime flow, contracts, and source map.
- [Memory helper](MEMORY-BRIDGE.md): process memory, bridge protocol, native proxy, and build details.
- [Python client](CLIENT.md): installation, operation, safety, and diagnostics.
- [Client architecture](ARCHITECTURE.md): client responsibilities, data flow, and tests.
- [Test room](TEST-ROOM.md): disposable-room setup and end-to-end procedures.

## License

The root [LICENSE](../LICENSE) contains the project’s MIT license, Dear ImGui’s license, and tracker credits. The [APWorld license](../apworld/momo4/LICENSE) preserves Ordinary Magician’s original MIT notice and describes this distribution’s changes. Both files ship inside `momo4.apworld`.
