# Momodora RUtM Archipelago

Momodora RUtM Archipelago connects Momodora: Reverie Under the Moonlight **1.07** to an Archipelago room. The Python client runs natively on Linux or Windows. The Memory Bridge and DirectX startup proxy are Windows binaries for the game, including when it runs through Wine or Steam Proton.

## Play

Install the `momo4.apworld` file from the release ZIP with **Install APWorld** in the Archipelago Launcher, then restart the Launcher. Install the proxy and bridge beside the game executable as described in the [installation guide](python-client/INSTALL.md). For client commands, sync behavior, and troubleshooting, see the [Python client guide](python-client/README.md).

## Build

Build from the repository root:

```sh
# Linux
./build.sh

# Windows Command Prompt
build.bat
```

The build requires Python 3, a C# compiler (`mcs` or `csc`), and a 32-bit i686 MinGW-w64 C/C++ toolchain on `PATH`. It downloads and verifies Dear ImGui on the first build, so network access is required. The default upstream world checkout is `../MomodoraArchipelagoRandomizer`; use `--upstream PATH` to select another checkout. Use `--release-output PATH` to change the release ZIP path.

The build produces:

- `python-client/out/momo4.apworld`, containing the upstream world rules, Python Launcher client, and tracker web assets.
- `memory-helper/out/d3dx9_43.dll` and `memory-helper/out/MomodoraBridge/Momodora.MemoryHost.exe`, arranged like the game install layout in the release ZIP.
- `out/MomodoraAP.zip`, containing the APWorld, Windows bridge, DirectX proxy, setup guide, and notices.

Copy the contents of `memory-helper/out/` into the Momodora install directory to install the bridge and proxy. The APWorld is built separately at `python-client/out/momo4.apworld` for installation in Archipelago.

The Linux build cross-compiles the bridge and proxy for 32-bit Windows; it does not produce Linux game binaries. The Python client itself runs natively on Linux.

## Tests

Run the Python tests from the root:

```sh
python3 -m unittest discover -s python-client -p 'test_*.py'
```

## Project guides

- [Codebase map](CODEBASE.md): runtime flow, contracts, and source map.
- [Memory helper](memory-helper/README.md): process memory, bridge protocol, native proxy, and build details.
- [Python client](python-client/README.md): installation, operation, safety, and diagnostics.
- [Client architecture](python-client/ARCHITECTURE.md): client responsibilities, data flow, and tests.
- [Test room](python-client/test-room/README.md): disposable-room setup and end-to-end procedures.
- [Tracker notices](TRACKER-NOTICES.md): map-source attribution and bundled notices.

## License

The root [LICENSE](LICENSE) is the project license for code maintained in this repository. Bundled third-party and upstream materials retain their own terms: the upstream world license is included in the APWorld as `momo4/LICENSE`, Dear ImGui's license is in [memory-helper/DearImGui-LICENSE.txt](memory-helper/DearImGui-LICENSE.txt), and map/source attributions are listed in [TRACKER-NOTICES.md](TRACKER-NOTICES.md). These notices do not relicense third-party material under the project license.