# Momodora standalone client

First pass for Momodora: Reverie Under the Moonlight **1.07**.

- `memory-helper` builds the C# DLL. On Linux with Mono development tools installed, run `./memory-helper/build.sh`. It produces `memory-helper/Momodora.Memory.dll` and uses Windows process APIs at runtime. Keep the folder layout when copying to Windows.
- `python-client` is a standalone terminal client. Install dependencies with `python -m pip install -r python-client/requirements.txt`. The room connection and chat also run on Linux. Run game commands with Windows Python and the .NET Framework runtime, in the same Windows environment as the game.

Start Momodora, load a save, and run `python python-client/client.py --game-status` to check the attachment and read inventory without joining a room.

Run `python python-client/client.py wss://archipelago.gg:PORT SLOT` to connect to a room. For a room without TLS, specify `ws://HOST:PORT` explicitly. Add `--password` to be prompted privately. Use `/received` for the room's item history, `/game` for live inventory, and `/quit` to leave. Plain text sends chat.

## Recovering Dash

Back up the save and exit LiveSplit before using this first-pass client. Load the intended save and leave the character idle. Launch the client with `--allow-restore`, wait for Dash to appear in `/received`, then enter `/restore-dash`. This command checks the room's history and the live inventory before adding Dash, so repeating it while Dash is present leaves inventory alone. Verify the ability in game and save at a bell.

The client currently supports inspection and manual Dash recovery. Automatic grants, location reporting, shop replacement, DeathLink, and launcher integration are pending. The 1.07 location table is available to callers through the DLL's `ReadSource` method. The memory layout and inventory behavior were ported from the MIT-licensed MomodoraArchipelagoRandomizer project.

## Next milestones

1. Reach LiveSplit feature parity for 1.07, including location checks, item grants, shops, goal reporting, DeathLink, and reconnects.
2. Detect when Momodora starts, exits, or loads a save. Compare the active save against the room's received-item history and reconcile differences. Preserve unrelated game inventory and handle repeatable items and save rollback without duplicates.
3. Package the client with the existing `momo4` APWorld from MomodoraArchipelagoRandomizer, retaining its game name and item and location IDs. Register the client with the Archipelago Launcher.
