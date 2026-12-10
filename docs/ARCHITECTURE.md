# Python client architecture

This folder contains two clients for the same bridge: the Archipelago Launcher client with gameplay features, and a smaller standalone terminal client for status/inventory reconciliation. The build packages this repository’s Momodora world and Launcher client together.

## Launcher flow

```mermaid
flowchart TD
    Launch[Archipelago Launcher entry]
    Context[MomodoraContext]
    Server[Archipelago server loop]
    Inventory[GameWatcher<br/>history-gated inventory sync]
    Gameplay[Gameplay<br/>checks, shops, DeathLink, goal]
    Bridge[bridge.py TCP transport]
    Host[C# bridge<br/>127.0.0.1:43807]
    Toast[UDP toast sender<br/>127.0.0.1:43808]

    Launch --> Context
    Context <--> Server
    Context --> Inventory
    Context --> Gameplay
    Inventory --> Bridge
    Gameplay --> Bridge
    Bridge <--> Host
    Context --> Toast
```

Inventory writes wait until the server's item history is known and a loaded save has settled. Gameplay polling starts automatically for a connected Momodora slot and uses observed game snapshots to queue checks, handle shop stock, apply DeathLink/fast-kill behavior, and report the room goal. The standalone client in `client.py` talks directly to the room and reuses `inventory.GameWatcher`, but does not include the Launcher commands, gameplay watcher, or toast integration.

The Launcher routes polling and game diagnostics through the `GameplaySync`
gate in `bridge.py`. A pause waits for the active session, closes the gate,
and allows one cleanup session to restore temporary native overrides.
Failed cleanup leaves the gate closed. The Launcher drops live observations
and Temporary Checks, preserves pending check reports, and suppresses
in-game notifications and incoming DeathLink while paused. Resume starts
from a fresh game observation. The first Bellflower uses ordinary field-check
detection and inventory reconciliation.

Both clients retrieve the slot's **Munny Balance** from Archipelago data
storage using `momo4_munny_<team>_<slot>`. An absent key is read as zero. The
watcher waits for a settled save and a writable Memory Bridge. It sends
balance changes as absolute replacements and retries the same value until
the server confirms it with `SetReply`.

With Save Sync enabled, the **Temporary Munny Balance** stays in the game
until a bell save. The Launcher reads the value and save counter from the
same snapshot. The bell-saved value immediately becomes the restore target,
including during reconnect, until Archipelago confirms it as the Munny
Balance. A newer bell save can supersede a value awaiting confirmation.

The APWorld defines `save_sync` in its options and sends the setting in slot data. The Launcher gameplay watcher
keeps detected field checks and shop receipts as **Temporary Checks** until
the game reports a bell save. A save moves them to **pending checks**, which
the client sends and retries until the server confirms them. The save still
counts when the bell also resets the death counter. Death, a return to the
title screen, or a replacement game process discards temporary checks. The
client holds both sets in memory, so keep it running through confirmation.

The inventory watcher includes **Temporary Items** from Temporary Checks
when calculating how many items the slot should hold. After a bell save, it
keeps those saved rewards available until item history contains the matching
location and sender. The Memory Bridge checks the process, save counter,
death counter, and pickup flags before trimming or granting items. Save
Sync relies on the Launcher gameplay watcher.

Fresh Spring Leaf grants can set the same save flag as bathing the Maple Leaf.
Cinder Key reconciliation can set the key's pickup flag at its door. If the
slot has received the relevant item, the watcher can use the already-set
flag when the player visits the room of its missing check.

The inventory watcher passes the slot's managed and received item IDs to the
bridge. In a key's door room, the bridge uses those IDs to clear stale flags
for unreceived randomized keys during the inventory trim transaction.

The bridge also exposes a guarded, manual `clear-garden-key-flag` diagnostic
for testing the shared Garden Key pickup/door flag in live memory. It is not
part of normal client polling or inventory synchronization.

The bridge honors Choir’s Soft Tissue hand-in flag during inventory trim
and restoration. This consumes the in-game item while preserving receipt
history for Archipelago logic. Reloads use the flag from the loaded save.

To handle an early Soft Tissue grant that suppresses the vanilla pickup, the
gameplay watcher checks the slot's received items and live inventory and
equipment. It can report the missing check if the player holds the received
item in the pickup room. A set pickup flag in that room also lets gameplay
recover a pickup made with sync paused.

Gameplay resolves each scouted shop item against the receiving slot's item
catalog. It sends a bounded UTF-8 title and description in one Base64
argument. Once a placement is scouted, the title starts with a one-letter
classification in parentheses using Archipelago's item flag priority
(progression, useful, trap, then filler). The second page starts with
`Purchase:` and the full classification in parentheses, followed by the item name and the recipient
for remote placements. The watcher
refreshes labels after late scout data arrives
with the dialogue closed. While the token is installed, the watcher also
reapplies its label pointers if the game resets them, including during the
shop dialogue. Checked and pending shop locations use the matching token
as an inventory placeholder only during the conversation. When dialogue
closes, the watcher clears those placeholders before reading purchase
receipts. It releases stock when leaving the room or shutting down gameplay. Through a return to the title screen, the watcher
retains the original stock values so it can clear old tokens and reinstall
the shop from room state once the save loads.

Incoming DeathLink events are cleared when the room connection changes. An event received after the room connects stays queued through the gameplay watcher’s first poll. The watcher applies it once gameplay allows a health write and suppresses the outgoing echo when that death is observed.

## Build and package flow

```mermaid
flowchart LR
    World[Local APWorld source]
    Local[Python client modules and tracker web assets]
    Root[Root build.py]
    BridgeBuild[memory-helper/build_artifacts.py]
    BridgeOut[memory-helper/out/]
    Package[build_apworld.py]
    Archive[python-client/out/momo4.apworld]
    Release[out/MomodoraAP.zip]

    Root --> BridgeBuild --> BridgeOut
    Root --> Package
    World -->|world rules and data| Package
    Local --> Package
    BridgeOut --> Package
    Package --> Archive --> Release
```

Edit world rules, IDs, and generation options in [apworld/momo4](../apworld/momo4).
The build copies the world source verbatim and adds the Launcher modules,
tracker assets, and matching native bridge. Repeated items are constructed
individually in `Items.py`. The Karst City Bellflower follows the region
requirement, and the Cinder-side Whiteleaf vitality fragment belongs to
Cinder Chambers while retaining its existing location name and ID. The world source
descends from Ordinary Magician’s MIT-licensed world at revision
`6146d45e9898ca97f22e394866cacf3614e1e31a`. The original license is included
with the local sources and packaged APWorld. The project license and
third-party credits come from the root `LICENSE`.

The build writes the APWorld to `python-client/out/momo4.apworld`, the bridge
files to `memory-helper/out/`, and the release ZIP to `out/MomodoraAP.zip`.

## Source map

| File | Responsibility |
| --- | --- |
| [archipelago_client.py](../python-client/archipelago_client.py) | Launcher room context, history, watcher startup/shutdown, and toast routing |
| [commands.py](../python-client/commands.py) | Launcher `/map`, `/game`, `/toast`, `/shops`, `/gameplay_sync`, and `/verbose` command handling |
| [bridge.py](../python-client/bridge.py) | TCP framing, release handshake, connection lifetime, and bridge protocol errors |
| [constants.py](../python-client/constants.py) | Shared game name, bridge protocol, release version, and item-pool boundaries |
| [inventory.py](../python-client/inventory.py) | History-gated inventory reconciliation and the periodic inventory watcher |
| [munny.py](../python-client/munny.py) | Team-and-slot Munny balance state, acknowledgements, retries, and Save Sync sealing |
| [item_policy.py](../python-client/item_policy.py) | Managed item membership under the room's Hard Mode, Bug, and Vitality settings |
| [diagnostics.py](../python-client/diagnostics.py) | User-facing game status and the rotating inventory audit log |
| [game.py](../python-client/game.py) | Compatibility facade for older imports; new code should use the ownership modules directly |
| [gameplay.py](../python-client/gameplay.py) | Optional pickup/shop/death/goal event handling and gameplay polling |
| [game_snapshot.py](../python-client/game_snapshot.py) | Typed decoding of compact bridge gameplay observations |
| [toasts.py](../python-client/toasts.py) | Bounded loopback UDP datagrams sent to the in-game overlay. `MOMO2` uses ASCII text with optional separators (byte `0x1F` and six RGB hex digits) to change the color of subsequent text. |
| [client.py](../python-client/client.py) | Optional terminal room client, console commands, and local inventory status/sync; watcher reports are opt-in via `/verbose` |
| [launcher_entry.py](../apworld/momo4/launcher_entry.py) | Launcher component registered by the local world |
| [build_apworld.py](../python-client/build_apworld.py) | Packages local world rules, client modules, and native build outputs without rewriting source |
| [test_game.py](../python-client/test_game.py) | Bridge protocol stub, inventory watcher behavior, managed item pool, and APWorld inventory coverage |
| [test_build_apworld.py](../python-client/test_build_apworld.py) | Verbatim world packaging and release archive consistency |
| [test_client.py](../python-client/test_client.py) | Standalone terminal client's default-quiet watcher reports and `/verbose` command |
| [test_slot.py](../python-client/test_slot.py) | Disposable-room CLI for status, scouting, checks, and fixture setup |
| [test_toasts.py](../python-client/test_toasts.py) | Toast datagram bounds and loopback behavior |
| [Test room guide](TEST-ROOM.md) | Room setup and end-to-end fixture procedure |

For a first pass through the Launcher client, read
`MomodoraContext.on_package`, `Gameplay.poll`, and `GameWatcher.poll` in that
order. Their docstrings explain what each loop owns. Inline comments identify
the transitions where reconnects, bell saves, and partial item history affect
what can be sent or written.

## Follow the data

The inventory watcher invokes the Launcher's attachment toast when the bridge
returns a game PID for a new attachment. Regular polling of the same attachment
does not resend it. The toast uses the existing loopback sender and stays enabled
when item toasts are turned off.

- Room item history enters through `MomodoraContext.on_package`; `history_ready` prevents reconciliation against a partial history.
- `MomodoraContext.earned_items` turns server item IDs into local IDs. `GameWatcher.poll` computes desired quantities, trims managed excess, and restores missing items through the bridge.
- The first observed player-form change in a world scope emits an Archipelago `Say` packet and uses the standard in-game toast path. The bridge supplies the form in the gameplay snapshot.
- Gameplay observations are encoded by `GameMemory.ObserveGameplay`, decoded by `Snapshot.parse`, and compared with the previous snapshot before checks or other actions are sent.
- Location offsets and pool ownership are versioned data: compare [memory-helper/Sources107.cs](../memory-helper/Sources107.cs) with the APWorld locations/items when changing coverage.

## Tests

Run the Python tests from the project root with `python3 -m unittest discover -s python-client -p 'test_*.py'`. `test_slot.py` is a live-room CLI helper, not an automated unit test; use it only with the disposable test room described in [the fixture guide](TEST-ROOM.md).

## Launcher status and release bundle

`MomodoraContext` presents room identity and the server's checked/missing location set. It records new confirmations on room updates and preserves that observation on same-room reconnects. Initial room history supplies the count. The gameplay watcher supplies pending checks, shop tokens observed during dialogue, DeathLink state, and the goal-report flag. The inventory watcher supplies bridge attachment and save state plus the outcome of reconciliation. Save changes leave room progress intact. The main panel always reserves three rows for connection, game readiness, and check progress. Watcher and gameplay event messages are hidden by default and can be enabled in the Launcher or terminal client with `/verbose on`; Details shows room identifiers, bridge diagnostics, and the inventory watcher's sync and save observations. The save state comes from the bridge's in-game signal.

Every TCP session validates the protocol and exact release version before
sending a memory request. The APWorld packages [VERSION](../VERSION) alongside
the client. After checking the bridge's greeting, the client sends its own
version and waits for confirmation.

The gameplay watcher formats native pickup labels from the same scout data
as the full shop prompt and submits them with `pickup-labels` before checking
new pickup flags. Labels remain loaded through the pickup animation. The
watcher uses the current room’s unchecked field sources and
clears its labels after leaving those rooms, disconnecting, or pausing sync.
The same request sends each reward's native item ID for a local placement or
`-1` for a foreign placement so regular pickup popups can show its icon. The
bridge returns the source IDs whose native labels were actually installed; if
a pickup is later detected without one, the client sends the reward as an
overlay toast instead of silently losing the name.

Server-confirmed sources that appear uncollected in the loaded save use a
checked-location label and the Archipelago icon without requiring scout data.

Pickup text bridge errors and deferred writes are reported independently of
location checks. When scout data has not arrived for an available pickup, the
watcher reports that it is waiting for the placement before sending a label.

The `bridge-info` query returns write mode and the bridge executable's module build ID before process attachment. The watcher continues using the existing process, in-game, and inventory queries. Shop purchase status uses read-only inventory and equipment observations, while the existing receipt handler consumes tokens after dialogue closes.

The repository's `./build.sh` (Linux) and `build.bat` (Windows) invoke the shared root `build.py` orchestrator. It first calls `memory-helper/build_artifacts.py` for the single-file bridge executable and native DirectX startup proxy with the toast overlay, then calls `build_apworld.py` to embed the Python Launcher client and tracker web assets in the APWorld and package that APWorld, the host under `MomodoraBridge/`, the proxy, setup instructions, and licenses in `MomodoraAP.zip`. Running `build_apworld.py` directly also builds the memory artifacts unless `--skip-memory-build` is supplied. Use `--release-output PATH` to change the ZIP path.

## Item Tracker

`LIVE_MAP_ENABLED` enables the launcher entry point, Item Tracker server,
and Archipelago position publishing. The local `tracker_web/preview.py`
server serves the current source assets and sample state without caching.
It uses no Archipelago or game connection and holds palette changes in memory.

[tracker.py](../python-client/tracker.py) uses aiohttp to serve the bundled map and a read-only JSON snapshot
on an ephemeral loopback port. The browser polls once per second. The server
starts on demand from the client and closes on client shutdown. The map
requires the exact loopback host and sends no room credentials to the browser.

The gameplay watcher publishes the raw numeric room ID to Archipelago Data
Storage as `momo4_current_room_{team}_{slot}`. It replaces the value on room
changes and sends JSON null at the title screen or when the bridge becomes
unavailable. The client puts the value from its current connection’s
`SetReply` into `/state.json` as `current_room`. Reconnecting starts with an
unknown position until a fresh sample is confirmed. Other clients can read
or subscribe to the key. If the publisher disconnects, the server can retain
the last reported value.

The server's location list controls which checks appear. The tracker infers
the optional bug and vitality categories from those IDs, reads goal and Hard
Mode from slot data, and rebuilds the APWorld's region graph and rules. It
evaluates those rules with a fresh Archipelago collection state built from
received items after history sync. It evaluates the documented Garden Key skip
as a separate route by changing only the park entrance rule, so the check's
own item requirements still apply. Choir inherits the park gate through
the second Lubella fight and the Monastery Key gate through Fennel.
Bellflower - Karst City has no item requirement; reaching the Karst City region
is sufficient.
The packaged APWorld assigns Vitality Fragment - Whiteleaf Memorial Park
(source 44, room 168) to Cinder Chambers logic because it is on the Cinder-side
sliver. The boulder in room 164 separates that pickup from the rest of the park;
the second Lubella fight clears the boulder for access to the rest.
The browser joins the snapshot's AP source
indices to [rooms.json](../python-client/tracker_web/rooms.json). Its source table assigns each
mapped check to a Momodora 1.07 room ID or a list of merchant room IDs for
shared shop stock. Linked pins use the same location ID for selection,
collection status, and progress counts. The room table gives each room's piece
origin on the 4960 × 2480 map. The browser centers each check cluster on its
assigned piece, or places it above the gold save-bell square when one is present.
The Karst City Bellflower pin (source 2) uses live room 64 at `(2736, 1128)`.
The bridge accepts both room 64 and room 70 for pickup flag attribution.
In Sacred Ordalia Grove, room 35 is directly east of room 34, and room 39
is directly west of the upper tile of room 36.
The Dull Pearl shop in room 160 shares its map piece with a save bell.
On the tracker, Whiteleaf Memorial Park Ivory Bug 2 is in room
156 and Ivory Bug 3 is in room 155. In Royal Pinacotheca, the first and third
Vitality Fragment pins use the room pieces for 199 and 210, respectively.
Ivory Bug 2 is on the western piece (room 214) and Ivory Bug 3 is one piece
east (room 213).
The APWorld bundles the coordinate
table with all 241 room shapes mapped, UI assets, [license and tracker credits](../LICENSE), and
[`map-pieces.json`](../python-client/tracker_web/map-pieces.json). Each occupied 64 × 64 grid
piece stores its origin and a list of colored rectangles. The browser draws
each piece as an SVG group and uses the room topology for area colors and
map navigation. Tile visibility remains available to future live exploration
tracking through `togglePiece`. The floating fit and zoom controls stay above the scrolling map. The
page-level settings menu contains the check palette, area colors, and a room
number toggle for the toolbar readout and checks. The legend sits below
the map.
To regenerate the data with Pillow, run
`python3 python-client/tracker_web/vectorize_map.py /path/to/map_full.png`
using the map credited in the notices.

Cinder Chambers spider shop room 187 uses the piece at `(3888, 2024)`.
Room 191 uses the piece at `(3888, 2216)`. The Cinder Key,
Vitality Fragment 1, and Ivory Bug 2 checks share that room ID.

The palette uses shared CSS variables for map pins, legend swatches, and the
check list. Area colors use separate variables for SVG room interiors, with
defaults in `tracker_web/area-colors.json`. Both sets of overrides share the
existing palette endpoint. The loopback client validates and saves color overrides to
`momodora-map/palette.json` in the Archipelago user data folder. The settings
survive the tracker opening on a new port.

### Room shapes, areas, and temporary mapping tools

[map-topology.js](../python-client/tracker_web/map-topology.js) reads the artwork at its
native 8 × 8 sample grid per tile. Matching wide openings join tiles into
room shapes. Matching narrow openings between gray doorposts connect two
rooms, and closed or mismatched edges are treated as walls. Each room keeps
its existing check-pin anchor from `rooms.json`. **Follow player** scrolls to
the center of the whole room shape when enabled and when the live mapped
position changes. It uses bundled room IDs and resumes when a mapped room
becomes available.

The artwork’s interior palette identifies the areas. Sacred Ordalia Grove
and Frore Ciele share a source fill, so the tracker distinguishes them by
door distance from known room IDs within the shared color. The room shape
gets a single area fill while walls, doorposts, and save bells retain their
original colors.

The server stores visited rooms in `momo4_visited_rooms_{team}_{slot}` as
a dictionary of room ID strings to true. The client reads this history on
connect and merges newly observed IDs with the server’s atomic `update`
operation. It buffers visits while the history is loading and retains
unacknowledged visits across reconnects to the same slot. The tracker exposes
the confirmed IDs as `visited_rooms` in `/state.json`. The sidebar calculates
map completion against the bundled room IDs and check completion against
the slot's full check list. The same snapshot exposes the slot name, seed
name, and counts of items in the confirmed receipt history.

The browser hides unvisited room shapes and their checks by default.
A shared shop check appears once as soon as one of its rooms is visited,
and only its visited pins are visible. **Show whole map** reveals all room
shapes and brings mapped and unmapped checks into scope. **Show Collected**
and **Show Out of Logic** filter both the list and pins. Movement Exploit
checks are classified as in logic and retain the trick marker. The cartography editor
and its save endpoint stay disabled.

The version 2 export includes `rooms` (confirmed ID to pin origin),
`room_tiles` (confirmed ID to its member coordinates), `exits` (room shape
origins to destination origins), `suggestions`, and `conflicts`. The first
coordinate in each `room_tiles` entry is the room shape origin used by
`exits`. To update the bundled pin table, apply the export's `rooms` field
to `tracker_web/rooms.json` and retain its `sources` field.

A `FlagOnly` reconciliation response records a door flag repair in the audit
log while suppressing item restore messages and toasts.
