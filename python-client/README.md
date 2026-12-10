# Momodora RUtM Archipelago client

The Launcher client runs natively on Linux and Windows. The C# Memory Bridge runs beside Momodora: Reverie Under the Moonlight **1.07**, on Windows or in the same Wine prefix as the game.

For the project overview and root build instructions, see the repository [README](../README.md). For a code map, module responsibilities, and Mermaid runtime flows, see [ARCHITECTURE.md](ARCHITECTURE.md) and the [codebase map](../CODEBASE.md).

## Installation

Extract `MomodoraAP.zip` and follow the included Windows or Steam Proton instructions. The ZIP includes the APWorld, bridge executable, and DirectX proxy. See [Installation guide](INSTALL.md) for commands and manual launch.

Run `./build.sh` from the repository root on Linux or `build.bat` on Windows to build the bridge, native DirectX proxy, APWorld, Python Launcher client, tracker web assets, and release ZIP. The build requires Python 3, a C# compiler (`mcs` or `csc`), and the 32-bit i686 MinGW-w64 C and C++ compilers on `PATH`. The first build downloads and verifies a checksum-pinned Dear ImGui archive. The default expects a sibling checkout of `MomodoraArchipelagoRandomizer`. Pass `--upstream PATH` to select another checkout or `--release-output PATH` to set the ZIP destination. By default the build writes `python-client/out/momo4.apworld` and `out/MomodoraAP.zip`; bridge files are placed in `memory-helper/out/` in the same folder structure as the ZIP. The APWorld preserves upstream rules and IDs.

The Momodora panel appears below the room connection controls and keeps connection, game readiness, and check progress in fixed rows. Gameplay events appear in the client chat. **Details** shows the seed and slot number, save and inventory sync state, and bridge diagnostics. Use `/game` for live inventory or `/received` for the room's item history.

The Launcher summary shows connection, game readiness, and check progress.
Use `/verbose on` in the client console for inventory and watcher messages.

### Optional terminal client

Run `python3 python-client/client.py ws://HOST:PORT SLOT` from a source
checkout after installing `python-client/requirements.txt`. Use `wss://` for
TLS. Type `/received` to list deliveries, `/game` to inspect the local game,
or `/quit` to disconnect. Add `--sync-inventory` to enable inventory and
munny sync for a room with Save Sync disabled. Use the Launcher client for
sending gameplay checks and playing with Save Sync.

## Startup proxy and overlay

For the Steam 1.07 build, `./memory-helper/build-loader.sh` builds a 32-bit `d3dx9_43.dll` startup proxy using MinGW-w64 and builds the C# bridge. The native proxy loads with the game and starts the bridge without a console window. The bridge stays bound to that game process and stops when it exits. The native launcher runs in the game, and the C# memory manager stays in its own background process.

1. Close Momodora and any running bridge. In the game directory, rename the original `D3DX9_43.dll` to `MomodoraD3DXOriginal.dll` on first install. Keep that original file there so the proxy can forward calls to it.
2. Copy `d3dx9_43.dll` and the `MomodoraBridge` folder from the ZIP into the game directory. On upgrades, keep the original DLL backup and replace the proxy and host.
3. On Steam with Proton, set the game’s launch options to `WINEDLLOVERRIDES="d3dx9_43=n,b" %command%`. If you already set DLL overrides for the game, add `d3dx9_43=n,b` to that list.
4. Launch Momodora normally, load a save, and connect the native Archipelago client to your room.

To uninstall, remove the proxy and the `MomodoraBridge` subfolder, restore the original DLL's name, and remove the Proton DLL override. Steam file verification or updates may replace the proxy.

## Inventory reconciliation

The client waits for the server’s full item history, including explicit confirmation
when the history is empty. It then removes excess Archipelago item entries from
the scanned inventory, reduces excess charges and counters, and restores missing
items. Items outside the room's randomized pool are preserved, including vanilla
no-hit rewards when Hard Mode is off. Equipment slots are read separately. Sync clears
unearned equipped items and counts earned equipped items as present. Past
world progress is not reset. Save at a bell to keep the
changes. You can load a different save or start fresh while connected. The client reconciles the loaded inventory against the same room’s history.

With inventory sync enabled, Archipelago stores a **Munny Balance** for your
slot. It starts at zero when the server has no stored value. The client
restores that balance when you connect, load a save, or respawn. By default,
pickups and purchases update it immediately.

### Save Sync

Set `save_sync: true` under the Momodora options in your player YAML before
generating a room. With Save Sync enabled, use the Launcher client.

- **Temporary Checks** are checks found locally since your last bell save.
  Saving makes them pending checks, which the client sends to Archipelago.
- **Temporary Items** are randomized rewards for your slot that you can use
  before saving. Rewards for other slots are sent after you save.
- **Temporary Munny Balance** is the amount you can spend before saving.
  A bell save queues that amount for Archipelago to confirm as your Munny Balance.

Dying or reloading before a bell discards Temporary Checks and Temporary
Items and restores the saved balance. Items already delivered by Archipelago
stay available after death. Keep the client open until Archipelago confirms
your pending checks. The final boss completion is reported when the goal
conditions are met.

At the Garden, Cinder, and Monastery doors, inventory sync also clears stale
key flags for randomized keys the slot has yet to receive.
After trading the Hazel Badge to Eri, inventory sync keeps it consumed while
the loaded save records the trade.
Receiving the Fresh Spring Leaf upgrades the Maple Leaf in your inventory.

Before trying writes, back up the save and exit LiveSplit so a single client controls game memory. Live game compatibility still needs testing under Windows and Wine. In particular, verify charged actives, doors, inventory capacity, and save rollback before using this in a run.

## Gameplay checks

Once connected to a Momodora slot with a save loaded, the client watches
new pickup flags for all enabled field
locations, including bugs, vitality fragments, boss drops, and trade rewards.
The final boss is handled through the room's goal setting. Checks already
acknowledged by the server do not send twice, and the inventory diff removes
excess vanilla rewards.

If you receive Fresh Spring Leaf before visiting the pool, entering the spring
room with inventory sync enabled clears the check when the leaf grant has
already set the pool's flag.

If an early Cinder Key grant has set the key's pickup flag, entering the
pickup room with inventory sync enabled also reports the missing check.

If you receive Soft Tissue early, visit its Forlorn Monastery pickup room
with the item and inventory sync enabled. The client reports the check
automatically even if the vanilla pickup is hidden.

The first observed player-form change sends **Meow :3** to Archipelago chat once per connected world during the client session. It also displays the message in-game when toasts are enabled.

Shops temporarily use purchase tokens to distinguish the stock slots. Checked
locations appear sold out, including when the same location is stocked by
more than one merchant. Sold-out placeholders are inserted during shop
dialogue and cleared when it closes. Close the shop dialogue after buying
so the client can report the purchase.
Randomized stock uses **(P)**, **(U)**, **(T)**, or **(F)** at the start of the
shop title, for example **(P) Archipelago Item**. The second page shows a
purchase prompt such as **Purchase: (Useful) Necklace of Sacrifice for
TestHarness**. The recipient is shown for items sent to another slot.
If scouting finishes while the dialogue
is open, close and reopen it to refresh the text. Use `/shop` or `/shops` to see
the full names and recipients. Rebuild and update both the APWorld and the
Memory Bridge to use in-game shop names.

With inventory sync enabled, native field pickup messages show the scouted
reward once the client has loaded it for the current room. Expect text such
as **Got (Progression) Astral Charm for TestHarness**. Local rewards omit the
recipient. A confirmed pickup that reappears in a reloaded save shows
**Location Already Checked** and uses the Archipelago logo when its native
sprite is mapped.
Regular pickup popups with a mapped sprite show the local item's icon
or the Archipelago logo for a reward sent to another slot. The Archipelago logo
requires the matching startup proxy. Randomized Vitality Fragment popups omit the vanilla HP increase
line. The original text appears if the pickup has no mapped dialogue
entry, scouting is still pending, or two uncollected pickups in the room
share the same dialogue entry. If the bridge did not install a native label,
the client shows the reward name as an in-game toast when it detects the pickup.

DeathLink and Fast Kill follow the room’s settings automatically. Boss-only
DeathLink applies in boss rooms. The configured death count controls how many
eligible local deaths trigger an outgoing link. Incoming links can apply as
soon as the player is alive and dialogue has closed. The spider merchant
safeguard also runs automatically. Use a throwaway save for live coverage of each
location type.

## Inventory diagnostics

The launcher client prints its diagnostics path at startup. On Linux it is
`~/.local/state/momodora/inventory-client.log` by default. The bridge writes
`inventory-bridge.log` next to `Momodora.MemoryHost.exe`. Both logs rotate at 1 MiB.

The client records changes it observes in the live inventory, room, save counter,
and save state address, plus the sync state and earned item totals. The bridge
records planned memory changes, completed writes, and rollbacks. Match the
`trace=` value across both files. Observations are sampled about once a second.

The client and Memory Bridge must come from the same release. If **Details**
reports a bridge version mismatch, install the matching APWorld and bridge
binaries, then restart the Archipelago Launcher and bridge. If you use the
startup proxy, restart Momodora to reload the bridge.

### Temporarily switch to a vanilla save

Gameplay sync is on when the Launcher client starts. For a local vanilla
check, close any active menus and dialogue, enter `/gameplay_sync off`, and
wait for confirmation before leaving the Archipelago save. The Launcher
restores active shop and pickup overrides, then stops Memory Bridge reads,
writes, and new in-game notifications. The room connection stays open.

If the client reports a cleanup failure, gameplay sync is still off.
Close any active menus and retry `/gameplay_sync off`, or restart Momodora
while keeping the Launcher paused before loading the vanilla save. Use a
separate save. Turning off gameplay sync does not undo items already written
to the Archipelago save.

Return to the Archipelago save before entering `/gameplay_sync on`. The
first poll takes a fresh snapshot. Temporary Checks from before the pause
are discarded, and pending checks remain queued for Archipelago.

## In-game notifications

The startup DLL builds Dear ImGui's Direct3D 9 backend using a pinned source
archive and renders notifications at the top of the game window. When upgrading,
copy the rebuilt `d3dx9_43.dll` to the game directory and restart the game and
Archipelago Launcher. Keep the original graphics DLL under its existing backup
name.

At startup, the overlay displays the mod name and version. A second toast
appears when Momodora RUtM Client attaches to the game through the local bridge.
Both status messages stay enabled when item toasts are turned off.

Momodora RUtM Client shows newly received items and server-acknowledged checks.
Local pickup rewards use native dialogue, so the duplicate **Found** toast
is temporarily disabled.
Item names follow the Archipelago client palette for progression, useful, trap,
and filler items. Player names follow the same palette for your slot, shared
slots that include you, and other players.
Connecting to a room with existing history does not replay old receipt toasts.
When inventory sync restores missing items to a loaded save, it shows their
names or one summary for a larger batch. Up to
four messages stack and fade out after about three and a half seconds.

Use `/toast test` to check the overlay without a room, or `/toast off` and
`/toast on` to control item toasts. The client sends notifications only to
the game's loopback endpoint at `127.0.0.1:43808`.

## Momodora RUtM Archipelago Tracker

Use **Open Map** in the launcher or type `/map`. In portrait orientation, the
map appears above the collapsed **Player info** and **Item checks** panels.
Select a panel heading to expand it, or select a map pin to open **Item checks**
at the selected check. The player panel shows your
slot and seed under **Slot:** and **Seed:**, cleared checks out of the slot total under **Checks:**, the percentage of mapped
rooms visited under **Map Explored:**, and the inventory received from Archipelago. The map starts with rooms
you’ve visited and checks located in those rooms. Your current room gently
pulses when its location is available. With reduced motion enabled, it has a
steady highlight. **Fit map**, **−**, and **+** float in the
upper-right corner of the map. The page’s top-right **Settings** menu contains check and area colors, and
the legend sits below the map. Adjust colors in **Settings** to preview them,
then choose **Save colors** or **Restore defaults**. Enable **Show Room
Numbers** to display the current room in the map toolbar and room IDs on
checks. **Show Collected** and **Show Out of Logic** both start off.
These filters apply to both the check list and map pins. Movement Exploit
checks count as in logic and keep their distinct marker. Archipelago records visits
for your slot while the client is connected. Turn on **Show whole map** to
reveal every room and check. Existing visits from before this version appear
as you revisit those rooms.

### Tracker layout preview

To preview the tracker with sample checks and a sample player position, run
`python3 python-client/tracker_web/preview.py` from the repository root.
Open `http://127.0.0.1:38283/` and refresh after editing HTML, CSS, or
JavaScript. Palette changes during the preview stay in memory until it stops.

Door flag repairs for keys you already hold happen silently. Restored item
notifications still appear when the client adds a missing key.
