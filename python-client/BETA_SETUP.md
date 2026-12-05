# Momodora Archipelago beta setup

Use Momodora: Reverie Under the Moonlight **1.07** and the files from the same ZIP. Extract the ZIP, use **Install APWorld** in the Archipelago Launcher to install or replace `momo4.apworld`, then restart the Launcher. Keep `Momodora.MemoryHost.exe` and `Momodora.Memory.dll` together in the extracted folder. The client verifies that it and the running bridge have the same release version before connecting.

## Windows

Start Momodora. Open PowerShell in the extracted folder and run:

```powershell
.\Momodora.MemoryHost.exe --write
```

## Linux with Steam Proton

Start Momodora through Steam. With Protontricks installed, run this from the extracted folder to start the bridge in the game's Proton environment:

```sh
protontricks-launch --appid 428550 "$PWD/Momodora.MemoryHost.exe" --write
```

For a Wine installation, launch the bridge with `wine` in the same Wine prefix as the game and pass `--write`.

## Play

Keep the bridge running. Open **Momodora Client** in the Archipelago Launcher, connect to your room with your slot name, and load a save or start a new game. Follow any action shown below the connection line. The client restores the room's inventory automatically and keeps confirmed checks when you change saves. Save at a bell to persist inventory changes. Back up your saves before playing and disconnect before using a save you want to keep separate.

Open **Details** in the client to see the save and inventory sync state, bridge build, and diagnostics. If the bridge says it is read-only, restart it with `--write`.

The optional `d3dx9_43.dll` startup proxy is built separately with `memory-helper/build-loader.sh`. See **Optional startup proxy** in the repository's `python-client/README.md` for installation and the Proton DLL override. Use one bridge launch method at a time.
