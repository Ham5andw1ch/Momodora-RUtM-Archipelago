# Momodora Archipelago beta setup

Use the Steam build of Momodora: Reverie Under the Moonlight **1.07** and extract the release ZIP. Use **Install APWorld** in the Archipelago Launcher to install or replace `momo4.apworld`, then restart the Launcher.

## Install the startup proxy and overlay

1. Close Momodora. In Steam, open **Manage → Browse local files** for the game.
2. In the game folder, rename the original `D3DX9_43.dll` to `MomodoraD3DXOriginal.dll`. If that backup already exists from an earlier install, keep it and skip the rename. The proxy forwards DirectX calls to this original library.
3. Copy `d3dx9_43.dll` and the `MomodoraBridge` folder from the ZIP into the game folder, beside `MomodoraRUtM.exe`. If upgrading, replace the proxy and host. You can remove the old `Momodora.Memory.dll` from `MomodoraBridge`.
4. On Linux with Steam Proton, set this game's Steam launch options to `WINEDLLOVERRIDES="d3dx9_43=n,b" %command%`. If you already set DLL overrides, add `d3dx9_43=n,b` to the list. On Windows, launch through Steam as usual.

## Play

Start Momodora. The proxy starts the bridge automatically. Open **Momodora Client** in the Archipelago Launcher, connect to your room with your slot name, and load a save or start a new game. Follow any action shown below the connection line. The client restores the room's inventory automatically and keeps confirmed checks when you change saves. Save at a bell to persist inventory changes. Back up your saves before playing and disconnect before using a save you want to keep separate.

Open **Details** in the client to see the save and inventory sync state, bridge build, and diagnostics. If you started the bridge manually and it says it is read-only, restart it with `--write`.

## Manual bridge startup

To run without the proxy and in-game overlay, leave the original game DLL in place. Start Momodora and launch the host using one of these commands from the extracted ZIP folder.

- Windows PowerShell: `.\MomodoraBridge\Momodora.MemoryHost.exe --write`
- Linux with Protontricks: `protontricks-launch --appid 428550 "$PWD/MomodoraBridge/Momodora.MemoryHost.exe" --write`
- Wine: run `wine MomodoraBridge/Momodora.MemoryHost.exe --write` in the game's Wine prefix.

Use **Open Map** in the Momodora client to see check progress and reachability
on the room map in your browser. It uses your active Archipelago slot.
