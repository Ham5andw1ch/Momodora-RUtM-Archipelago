# Install Momodora RUtM Archipelago

You need the Steam build of Momodora: Reverie Under the Moonlight **1.07**, the Archipelago Launcher, and your room address and slot name.

Extract the release ZIP. In the Archipelago Launcher, choose **Install APWorld** and select `momo4.apworld`, then restart the Launcher. Use the APWorld, proxy, and bridge from the same ZIP so their versions match.

## Install the startup proxy and overlay

1. Close Momodora. In Steam, open **Manage → Browse local files** for the game.
2. In the game folder, rename the original `D3DX9_43.dll` to `MomodoraD3DXOriginal.dll`. If that backup already exists from an earlier install, keep it and skip the rename. The proxy forwards DirectX calls to this original library.
3. Copy `d3dx9_43.dll` and the `MomodoraBridge` folder from the ZIP into the game folder, beside `MomodoraRUtM.exe`. If upgrading, replace the proxy and host. You can remove the old `Momodora.Memory.dll` from `MomodoraBridge`.
4. On Linux with Steam Proton, set this game's Steam launch options to `WINEDLLOVERRIDES="d3dx9_43=n,b" %command%`. If you already set DLL overrides, add `d3dx9_43=n,b` to the list. On Windows, launch through Steam as usual.

## Play

Start Momodora. The proxy starts the bridge automatically. Open **Momodora RUtM Client** in the Archipelago Launcher, connect to your room with your slot name, and load a save or start a new game. Follow any action shown below the connection line. When connected to a Save Sync room, save at a bell to move temporary checks into the pending checks the client sends to Archipelago. The client restores the room's inventory automatically and keeps confirmed checks when you change saves. Save at a bell to persist inventory changes. Back up your saves before playing and disconnect before using a save you want to keep separate.

Open **Details** in the client to see the save and inventory sync state, bridge build, and diagnostics. If you started the bridge manually and it says it is read-only, restart it with `--write`.

## Manual bridge startup

To run without the proxy and in-game overlay, leave the original game DLL in place. Start Momodora and launch the host using one of these commands from the extracted ZIP folder.

- Windows PowerShell: `.\MomodoraBridge\Momodora.MemoryHost.exe --write`
- Linux with Protontricks: `protontricks-launch --appid 428550 "$PWD/MomodoraBridge/Momodora.MemoryHost.exe" --write`
- Wine: run `wine MomodoraBridge/Momodora.MemoryHost.exe --write` in the game's Wine prefix.

Use **Open Map** in the launcher to view explored rooms and nearby item
checks. Turn on **Show whole map** to reveal the full tracker.
