# Momodora standalone client

The client runs natively on Linux. The C# memory bridge runs beside Momodora: Reverie Under the Moonlight **1.07**, on Windows or in the same Wine prefix as the game.

For a code map, module responsibilities, and Mermaid runtime flows, see [ARCHITECTURE.md](ARCHITECTURE.md). The project-wide index is [CODEBASE.md](../CODEBASE.md).

## Beta setup

Extract `Momodora-Beta.zip` and follow the included Windows or Steam Proton instructions. The ZIP includes the APWorld, bridge executable, and DirectX proxy. See [Beta setup](BETA_SETUP.md) for commands and manual launch.

Run `./build.sh` from the repository root to build the ZIP on Linux with Python 3, Mono development tools, and the 32-bit MinGW-w64 C and C++ cross-compilers installed. The first build uses `curl`, `sha256sum`, and `tar` to download and verify Dear ImGui. The default expects a sibling checkout of `ordinary-magic/MomodoraArchipelagoRandomizer`. Pass `--upstream PATH` to select another checkout or `--release-output PATH` to set the ZIP destination. By default the build writes `python-client/Momodora-Beta.zip` alongside `python-client/momo4.apworld` and leaves the bridge executable and DirectX proxy in `memory-helper/`. The APWorld preserves upstream rules and IDs.

The Momodora panel appears below the room connection controls. It shows the connection and game version, any action needed before play, and run progress such as confirmed checks and goal requirements. A shop token observed during dialogue is shown separately from checks queued for server confirmation. **Details** shows the seed and slot number, save and inventory sync state, and bridge diagnostics. Use `/game` for live inventory or `/received` for the room's item history.

For the optional standalone terminal client, install `python-client/requirements.txt` and run `python3 python-client/client.py wss://archipelago.gg:PORT SLOT --sync-inventory`. For a room without TLS, specify `ws://HOST:PORT` explicitly. Neither Python client needs Wine or a Python process-memory package.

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
changes. You can load a different save or start fresh while connected. The client reconciles the loaded inventory against the same room’s history. Use `/inventory_sync off` to pause inventory reconciliation, field checks, and shop tracking, and `/inventory_sync on` to resume them.

With sync enabled, each room slot keeps its own munny balance. A slot
with no stored value starts at zero, even if your loaded save has munnies.
The client restores the stored balance when you connect, load a save, or
respawn. By default, pickups and purchases update that balance immediately. Munny
sync pauses with inventory sync and does not add location checks.

### Save Sync

Set `save_sync: true` under the Momodora options in your player YAML before
generating a room. The default sends checks immediately. With Save Sync on,
use the Launcher client. If a pickup or purchase contains an item for your
slot, you can use a temporary copy of that randomized item before saving.
A check for another slot queues the delivery until you save at a bell.
Inventory sync removes the vanilla pickup. Death or a reload before saving
discards the unsaved queue and its temporary items. The Momodora panel shows how many checks are waiting for a bell.

Items already delivered by Archipelago stay available after death. With
Save Sync enabled, loading a save restores the slot's banked munny balance.
Pickups and purchases change what you can spend this life. A bell saves the
resulting balance to Archipelago alongside the queued checks. Death or a
reload before the bell restores the banked balance, so unsaved shop
purchases are refunded and unsaved earnings are lost. Final boss
completion reports when the goal conditions are met. Keep the Launcher client open until the room
acknowledges your saved checks.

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
pickup room with inventory sync enabled also clears the pending check.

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
memory bridge to use in-game shop names.

With inventory sync enabled, native field pickup messages show the scouted
reward once the client has loaded it for the current room. Expect text such
as **Got (Progression) Astral Charm for TestHarness**. Local rewards omit the
recipient. Randomized Vitality Fragment popups omit the vanilla HP increase
line. The original text appears if the pickup has no mapped dialogue
entry, scouting is still pending, or two uncollected pickups in the room
share the same dialogue entry.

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

The client and memory bridge must come from the same release. If **Details**
reports a bridge version mismatch, install the matching APWorld and bridge
binaries, then restart the Archipelago Launcher and bridge. If you use the
startup proxy, restart Momodora to reload the bridge.

## In-game notifications

The startup DLL builds Dear ImGui's Direct3D 9 backend using a pinned source
archive and renders notifications at the top of the game window. When upgrading,
copy the rebuilt `d3dx9_43.dll` to the game directory and restart the game and
Archipelago Launcher. Keep the original graphics DLL under its existing backup
name.

At startup, the overlay displays the mod name and version. A second toast
appears when Momodora Client attaches to the game through the local bridge.
Both status messages stay enabled when item toasts are turned off.

Momodora Client shows newly received items and server-acknowledged checks.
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

## Live progress map

Connect the **Archipelago Momodora Client** to your slot and select **Open Map**
or type `/map`. The client opens a browser tab on loopback. The map uses the
connected slot's check list, received items, and options without a tracker YAML.
The header shows the exact in-game room number, including rooms that have no
map coordinates yet. Archipelago confirms each position change and the browser
refreshes once a second. The room number is unavailable at the title screen
or when the bridge cannot report a position.

Use the zoom controls to inspect the map. **Follow player** centers the map
on your current room and follows you into subsequent mapped rooms. From
**Fit map**, it zooms in before centering. Select a dot to read the check and its
logic status, or select a check in the list to move the map to its pin. The
region and **Show missing only** filters apply to both views. Newly confirmed
checks flash on the map. Shared shop stock has a pin at each merchant and one
entry in the check list. Buying it at any merchant marks all of its pins as
collected.

The full vector map is bundled and works offline. Enable **Inspect pieces**
to see the grid and known game room IDs. Click a piece to hide it or click
its dashed outline to show it again. **Restore pieces** brings them all back.

The map marks remaining checks in or out of logic after slot inventory syncs. The movement-exploit marker currently covers the
Bakman Patch Garden Key skip. With Hard Mode enabled, a check can be both in
logic and dependent on that movement exploit. The tracker follows the slot's
inventory even when the game is closed.

Expand **Check colors** to preview and save your own palette, or use
**Restore defaults** to reset it. The default gray, green, red, blue, and gold
markers each have a distinct shape, and the check list displays the status
in text. Saved colors carry over when you reopen the map.

### Map room numbers during testing

The map shows each area in its own color. Expand **Map area colors** for the
legend, or inspect a tile to see its area.

1. Turn on **Map rooms** and click any tile in a room. Enter its room number
   or choose **Assign current room**. The assignment applies to the entire
   shape joined by wide openings.
2. Leave **Map rooms** on as you travel. Narrow openings provide the default
   exits. If exactly one visible exit leads to an unlabeled room and the new
   live ID is unassigned, the destination gets a yellow room number with a
   question mark. Click it to confirm or dismiss the suggestion. Suggestions
   can support further deductions. Use **Confirm all suggestions** to accept
   all pending suggestions that have no room ID conflicts. The marked and unmarked tally counts room
   shapes once each and shows how many marked rooms are still suggestions.
3. Use **Edit exits** for exceptions. Select the complete list of direct
   destinations and save it, or choose **Use shape exits** to restore the
   defaults.
4. Choose **Export mapping JSON** to download room IDs, all their tile
   coordinates, exit lists, and pending reviews. Edits persist across tracker
   restarts.

Door flag repairs for keys you already hold happen silently. Restored item
notifications still appear when the client adds a missing key.
