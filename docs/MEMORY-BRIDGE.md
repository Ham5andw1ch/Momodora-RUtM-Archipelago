# Memory helper

This folder owns the Windows-process boundary for Momodora 1.07, plus the optional native startup proxy and Direct3D 9 toast overlay. Keep game-specific offsets and layouts here; the Python client should only speak the bridge protocol.

The project [README](README.md) is the project entry point. The root [LICENSE](../LICENSE) contains both the project’s MIT license and Dear ImGui’s full notice.

Inventory reconciliation uses the loaded save's Eri trade flag (source 29)
to keep a spent Hazel Badge consumed. The bridge trims a previously restored
badge and skips future grants while that save records the completed trade.
Fresh Spring Leaf grants replace Maple Leaf in its existing inventory slot and
initialize the matching use count. Trimming also repairs saves with both leaves
and restores Maple Leaf if an unearned upgrade must be removed.

## Return Charm

The Steam 1.07 startup proxy makes the Return Charm available the first time
the player opens Equipment on a new or existing save. It uses local item ID 33
and its Archipelago icon. Equip it in an active slot, close the menu, select
that slot, and use the normal item button. The charm has unlimited uses and
works without a server connection. It returns the player to the opening forest
in human form using the current save's live state.

`MomodoraRecovery.c` checks the native inventory and item-use call sites before
installing its hooks. Those hooks run on the game thread and use the native
inventory lists and warp routine. The bridge keeps the charm's uses aligned
during inventory reconciliation. The charm is available whenever the startup
proxy is installed, including when the client is disconnected or gameplay
sync is paused.

## Runtime flow

```mermaid
flowchart TD
    Start[Manual start or loader proxy]
    Loader[MomodoraLoader.c<br/>validate game and launch host]
    Python[Python client]
    Host[MemoryHost.cs<br/>loopback TCP server]
    Request[Request line]
    Dispatch[Execute command]
    Attach[GameMemory.Attach<br/>validate process and build]
    Operation[Read, observe, or guarded write]
    Reply[ok/error response line]
    Source[Sources107.cs<br/>location-to-offset map]
    Overlay[MomodoraOverlay.cpp<br/>UDP receive and D3D9 draw]
    Game[Momodora 1.07]

    Start --> Loader --> Host
    Start --> Host
    Python <-->|TCP 43807| Host
    Host --> Request --> Dispatch --> Attach --> Operation --> Reply
    Source --> Operation
    Python -->|UDP 43808| Overlay -->|Direct3D 9| Game
```

The bridge accepts one TCP connection at a time on `127.0.0.1:43807`.
Each connection starts with `ok<TAB>momodora-memory/2 VERSION`. The first
client line must be `hello momodora-memory/2 VERSION` with the exact version
embedded from [VERSION](../VERSION). The host echoes its greeting on success
and closes the connection on mismatch, before attaching to the game or
processing commands. It attaches lazily when the first request arrives, reuses the attachment while the process is alive, and releases it when the client disconnects. Writes require `--write` and a loaded save; the code rechecks expected values and game state before applying multi-field changes.

The `pickup-labels ROOM [SOURCE:ICON:LABEL ...]` request accepts base64-encoded
UTF-8 labels up to 239 bytes. The icon is the local Momodora item ID,
or `-1` for a reward sent to another slot. On regular pickups, the bridge
temporarily replaces the native dialogue sprite frame with the reward frame.
The startup proxy installs the Archipelago icon in unused inventory frame 33
after identifying the Steam 1.07 texture atlas. Foreign pickups keep their
native icon if the proxy cannot install the replacement. Pickups with no native
sprite display or with a shared native frame value keep their existing
presentation. A local Vitality Fragment reward uses the shared fragment icon. The writable Steam 1.07 bridge preloads native
pickup dialogue through the upstream source-to-string map and checks each
English dialogue key against the loaded language table before writing. It replaces a
GameMaker string reference only when one uncollected source in the current
room uses that entry. The bridge retains the original references and restores
them when the client clears the labels or enters a different room. Labels stay
loaded after the pickup flag changes so a delayed popup can still read them.
For randomized Vitality Fragment popups, the bridge also clears the separate
HP increase line and restores it with the original pickup text. For relabeled
Ivory Bug pickups, the bridge temporarily assigns the pickup to the native
plain-text renderer through its unused `sys_dia11` case. The bridge checks
both Steam 1.07 comparison literals before updating their bytes and restores
them when the label is released. Use room
`-1` with no labels to clear them regardless of room. Writes wait for conversation to
close. The response is `True|SOURCE,...` for installed labels or
`False|SOURCE,...` when a write was deferred; the source list identifies labels
that were successfully installed during that request.

The `shop-set SOURCE EXPECTED REPLACEMENT [LABEL]` request accepts a
Base64-encoded label containing a UTF-8 title (up to 47 bytes), a NUL
separator, and a UTF-8 second-page description (up to 239 bytes). A payload
without a separator uses the default title.
The bridge caches immutable GameMaker label buffers for the game process
lifetime. Stock changes update the label pointers in the same guarded write.
In room 160, the Dull Pearl merchant slot (source 13) uses offset `0x50`.
The adjacent offset `0x60` holds a player array used during the Step event.
In 1.07, the Cinder Chambers merchant's Red Ring slot (source 14) uses
shop table offset `0x80`, matching the upstream merchant inventory routine.
`shop-label SOURCE TOKEN LABEL` repairs only the label pointers when
the source still contains that token in its shop room. The command can run
during dialogue to recover text the game has reset. `shop-hold SOURCE:TOKEN[,SOURCE:TOKEN...]`
appends the matching sold-out tokens to the live inventory only during a shop
conversation. The bridge checks the stock, room, and inventory capacity before
appending the tokens together. `shop-clear TOKEN[,TOKEN...]` removes these
tokens when the dialogue closes or stock is released.

Inventory edits keep the GameMaker item ID and remaining-use lists aligned. The
1.07 item grid supplies the initial uses for each entry. A maximum of `-1`
means unlimited uses. Reconciliation restores that value in the inventory and
in any active equipment slot holding an earned unlimited-use item. This also
repairs items delivered by older bridges. Both lists must have enough capacity
already allocated by the game for an inventory edit.

Inventory trim clears the Garden, Cinder, and Monastery key flags in their
respective door rooms when the key is randomized and absent from the slot's
received inventory. The bridge uses the same room and save checks as the rest
of the inventory transaction. Outside the door rooms, the pickup watcher can
observe the vanilla flags as usual.

The `gameplay` reply contains pipe-separated room ID, save count, death count,
health, cutscene, conversation state, checked field sources, spider merchant
state, room sources, player form, and game PID. Source lists use commas.
Bellflower reconciliation uses the same inventory requests as other pickups.

The `munny` request returns `balance|deaths` for a live player, or an empty
reply while no save is loaded or the player is dead. The 1.07 balance is a
GameMaker double at `Follow(0x2379600, 0x0, 0x4) + 0x540`. The
`restore-munny EXPECTED DEATHS BALANCE` request checks write mode, loaded
state, dialogue, the observed balance, and the death count before writing.
The `gameplay save-sync` observation appends the live munny balance to the
gameplay snapshot when the player is alive. A Save Sync restore also supplies
the observed process ID and save count after the normal arguments.

For a temporary live-memory experiment, `clear-garden-key-flag PID SAVES
DEATHS ROOM` clears Garden Key source 4 only when its current flag is `1` and
the process, save count, death count, and room still match the supplied
observation. It also requires write mode, a loaded save, and closed menus and
conversations. This changes live memory only; the game may persist it on a
later save. Re-enter the room to observe any gate behavior. Do not use this as
normal inventory synchronization.

For Save Sync the
client can append `PID|SAVES|DEATHS|FIELD_SOURCES` to `trim-inventory`.
The bridge checks these observations against live memory before trimming and
again before applying the diff. A temporary `reconcile` request carries the
same guard so an unsaved reward cannot be restored to a later life.
Temporary Fresh Spring Leaf grants leave the spring pickup flag alone.

The Launcher's `/gameplay_sync off` gate is on the Python side. When needed,
its final session sends `pickup-labels -1`, restores native shop stock with
`shop-set`, and clears outstanding shop tokens with `shop-clear`. After that
transition the Launcher leaves the listening host idle.

## Source map

| File | Responsibility |
| --- | --- |
| [MemoryHost.cs](../memory-helper/MemoryHost.cs) | CLI flags, parent-process lifetime, TCP session framing, command dispatch, and audit log |
| [GameMemory.cs](../memory-helper/GameMemory.cs) | 1.07 process attachment, state observations, inventory trim/reconcile, and low-level process memory access |
| [Sources107.cs](../memory-helper/Sources107.cs) | 83 source IDs mapped to 1.07 field offsets, shop status, and room membership |
| [MomodoraLoader.c](../memory-helper/MomodoraLoader.c) | 32-bit startup proxy; validates the game image and launches the bridge with a parent PID |
| [MomodoraRecovery.c](../memory-helper/MomodoraRecovery.c) | Game-thread inventory and active-item hooks for the Return Charm |
| [MomodoraLoader.def](../memory-helper/MomodoraLoader.def) | D3DX exports forwarded by the startup proxy |
| [MomodoraOverlay.cpp](../memory-helper/MomodoraOverlay.cpp) | D3D9 hooks, bounded UDP toast receive, and Dear ImGui drawing |
| [GameMemory.Shops.cs](../memory-helper/GameMemory.Shops.cs) | Shop stock, temporary tokens, and purchase receipts |
| [GameMemory.PickupLabels.cs](../memory-helper/GameMemory.PickupLabels.cs) | Room-scoped pickup text and sprite overrides, including restoration of the original values |
| [GameMemory.LabelBuffers.cs](../memory-helper/GameMemory.LabelBuffers.cs) | Process-lifetime GameMaker text buffers shared by shops and pickups |
| [CMakeLists.txt](../memory-helper/CMakeLists.txt) | Compiles the managed bridge, Dear ImGui objects, and 32-bit Windows startup DLL |

The native source comments describe when a request is safe to apply. Follow
the staged inventory diff through its final pointer and byte checks before
changing a write. For a new snapshot field, update the matching Python
decoder and this protocol guide together.

## Reading the 1.07 memory layout

The historical reverse-engineering reference is Ordinary Magician’s LiveSplit mod's `Mod/GameMonitor.cs`
Steam 1.07 branch and `Mod/Randomizer.cs` item routines. The revision used to cross-check this map was `6146d45e9898ca97f22e394866cacf3614e1e31a`.
These citations record provenance. The build and runtime use this repository’s memory maps and APWorld. The pointer paths and item behavior below describe the supported build. Some
layouts, including the equipped-use array and popup overrides, come from
this project's subsequent reverse-engineering work.

### Addresses and values

`Follow(root, offsets...)` starts at the loaded module base plus the root
RVA. It reads a 32-bit pointer, adds the next offset, and repeats, including
a final dereference. An offset added to its return value selects a field in
the resolved object. For example, the long save path yields the loaded save
data. Adding `0xF0` selects the first Bellflower's flag, which is a
GameMaker double whose set value is `1.0`.

| Location | Interpretation in Steam 1.07 |
| --- | --- |
| Module base + `0x237C360` | Direct 32-bit room ID |
| `Follow(0x2379600, 0, 4)` | Live global state. `+0x540` is Munny, `+0x670` is dialogue, `+0x790` is in-game, and `+0xAD0` is inventory-open. |
| `Follow(0x2379600, 0, 4, 0x60, 4, 4)` | Loaded save fields. The first double is the save count. The field source table gives the offsets of pickup flags. |
| `Follow(0x2371EA8, 4)` | Live player state. Current HP starts at `+0x00`, max HP at `+0xA0`, and the death count at `+0x530`. The shop source table gives the offsets of merchant stock IDs in this object. |
| `Follow(0x23782DC, 0x1AC)` and `Follow(0x23782DC, 0x1B0)` | Parallel inventory ID and remaining-use lists. Header `+0x04` is the count and `+0x0C` points to the first cell. |
| `Follow(0x23782F4, 0x14, 0)` | Item-info grid. Each item row spans `0x60` bytes. Shop strings sit at `+0x10` and `+0x20`. The default/max-use value is at `+0x40`. |

The list cells used here are 16 bytes. A real value uses the first eight
bytes for its double and has a zero tag at `+0x0C`. The bridge reads
preallocated capacity from the word at buffer address minus `0x10`. When
removing an inventory item, it compacts the ID list and rebuilds the uses list
from the same retained indices. This preserves spent finite uses. The player
also holds five equipment IDs and a distinct three-element active-use array.
Restoring an unlimited-use item can require repairing both its inventory
uses and its equipped uses to the `-1.0` sentinel. See `f10088e` for the
equipped-use repair.

Bellflower, Passiflora, and Tainted Missive each have a live capacity in the
item grid and a capacity in the loaded save. Both fields are reconciled.
Crest Fragment ownership uses inventory entries plus a saved count. Vitality
Fragments use a saved count plus a difficulty-dependent max-HP adjustment.
These are the representations used by the game's item routines and mirrored
in the upstream mod. Eri's trade and Choir's hand-in use save flags to
distinguish a consumed item from a missing delivery.

### Evidence for popup overrides

For intermittent pickup failures, search `inventory-bridge.log` beside the
Memory Host for `pickup-lookup` and `pickup-write`. Match each launch to its
`started parent=` line. The bridge logs the first successful preparation and
the first failed lookup per dialogue offset, table path, and stage for each game
process. Each lookup names the room, expected key, table path, resolved table
and entry addresses, key tag and bytes when readable, and any error. The bridge
tries the `+0xC` localization chain first and falls back to the upstream `+0x8`
chain if the first lookup cannot verify the expected key. The `cleanup`,
`prepare`, and `recheck` stages distinguish an old override lookup from the initial and
final lookups for a new write. The first applied and deferred writes per
offset are also logged. The log excludes the replacement label text.

The pickup string map starts from GameMonitor's source-to-dialogue mapping.
For Bellflower, four compiled frame values at RVAs `0x8DCF40`,
`0x8DD000`, `0x8DD870`, and `0x8DDD80` decode as a double `4.0` followed
by two zero words in the installed executable. The Memory Bridge verifies
the full value cell before replacing its upper double word. The Ivory Bug
renderer has separate comparison literals at `0x8DFA54` (`sys_dia03`) and
`0x8DFA77` (`sys_dia11`). The second case renders plain text. The override
checks the original bytes of both literals before allowing a randomized
bug popup to take that case. See `ff31cc3`, `ccdd8f9`, and `0c64800`.
The native proxy separately verifies the pickup icon atlas by its dimensions
and byte fingerprint before uploading the icon.

### Limits of the checks

The executable check is a PE image-size match of 40,222,720 mapped bytes.
The bridge then checks assumptions at individual operations, such as array
types and counts, expected dialogue keys, unchanged bytes, and the current
room and save. These guards help reject stale observations. The game can
still run between those checks and the writes, and rollback after a failed
write is best-effort. Revalidate a changed layout in a disposable save.
The Python tests exercise the protocol and client decisions with stubs.
The static executable checks above confirm the stored image and constants.
Live tests are needed to verify pointer lifetimes and game behavior.

## Change guide

- A new client operation needs both a request producer in `python-client/game.py` or `python-client/gameplay.py` and a matching parser/dispatch branch in `MemoryHost.cs`.
- A new item/location address belongs in `Sources107.cs`; inventory policy and safe mutation belong in `GameMemory.cs`.
- The Steam 1.07 room data places Royal Pinacotheca's third Vitality Fragment (source 52, `VitFrag13`) in room 210 (`rmPaint12B`). Field checks use this room ID to attribute the pickup flag.
- Never reuse a 1.07 offset for another executable build without validating its memory layout. `GameMemory.Attach` and the loader deliberately reject unknown image sizes.
- Keep observations read-only. For mutations, prefer expected-value checks and the existing `MemoryChange` application/rollback path rather than direct writes.
- The overlay accepts legacy `MOMO1` plain-text toasts and `MOMO2` toasts with inline RGB spans over loopback UDP. Colored spans share the same wrapping and fade as the rest of the toast.
- The loader opens the overlay's toast socket before starting the bridge so a client can send an attachment toast before the first rendered frame. The overlay queues its own versioned startup toast once, on the first frame it can draw. The build reads the version from [VERSION](../VERSION).
- The loader and overlay are optional. The `bridge` preset supplies the executable for the manual bridge workflow.

## Build

Use the [build guide](BUILD.md) to build and package the native
artifacts. For just the C# host, run `cmake --preset bridge` and
`cmake --build --preset bridge` from the repository root. That preset
requires Ninja and a C# compiler. For both Windows binaries without
packaging, configure the release preset and build the `memory-bridge`
and `startup-dll` targets. The DLL uses the i686 MinGW-w64 toolchain
and the exports in `MomodoraLoader.def`.

Native outputs in `memory-helper/out/` mirror the game install layout in
the release ZIP. Copy those files beside `MomodoraRUtM.exe` to install them.

## Launcher diagnostics

The launcher's status panel uses `bridge-info` to read `True|BUILD_ID` or `False|BUILD_ID` after the version handshake. This command works before game attachment. The build ID is the host assembly's module version ID. A successful process attachment identifies the supported 1.07 build.

The release ZIP at repository-root `out/MomodoraAP.zip` contains `MomodoraBridge/Momodora.MemoryHost.exe` and the 32-bit DirectX proxy with the toast overlay. The APWorld at `python-client/out/momo4.apworld` embeds the same host executable. See [Installation guide](INSTALL.md).

The `reconcile` command returns `FlagOnly` when it repairs a Garden, Cinder,
or Monastery Key door flag while the player already has the key. Item restores
return `True`, and commands that make no change return `False`.

The Choir hand-in marks Soft Tissue spent using the native 1.07 save-state
entry 152 (offset `0x980`). The bridge skips restoration and trims lingering
copies from inventory and equipment when this flag is set.
