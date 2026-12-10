# Codebase map

This project connects Momodora: Reverie Under the Moonlight 1.07 to an Archipelago room. The Python side owns room state and gameplay policy; the C# side is the narrow Windows-process memory boundary. Start here, then follow the area guide that matches the work.

Both clients use the game watcher to sync the Munny Balance stored in
Archipelago for each team and slot. The Memory Bridge
reads the live balance and restores it when a save loads or the player respawns.

For rooms generated with Save Sync, the Launcher client keeps Temporary Checks in memory and keeps changes to the Temporary Munny Balance local until the game reports a bell save. The inventory watcher
reconciles local randomized rewards during that interval, and the bridge
checks the live save state before applying inventory changes.

## Runtime flow

```mermaid
flowchart LR
    Room[Archipelago server]
    AP[Python Archipelago client]
    CLI[Optional terminal client]
    Watch[Inventory and gameplay watchers]
    Bridge[C# Memory Bridge<br/>127.0.0.1:43807]
    Game[Momodora 1.07]
    ToastSender[Python toast sender]
    Overlay[In-game overlay]
    Loader[Optional startup proxy]

    Room <-->|WebSocket protocol| AP
    Room <-->|WebSocket protocol| CLI
    AP --> Watch
    CLI --> Watch
    Watch <-->|line protocol| Bridge
    Bridge <-->|guarded reads and writes| Game
    AP --> ToastSender
    ToastSender -->|UDP 43808| Overlay
    Overlay -->|Direct3D 9 rendering| Game
    Loader -->|starts host| Bridge
```

The optional startup proxy launches the bridge beside the game. It is an alternative to starting `Momodora.MemoryHost.exe` manually; it does not change the Python-side protocol.

The Item Tracker reports position and stores visited rooms in Archipelago by team and slot. The browser defaults to explored rooms and their checks. The standalone preview serves the same view with sample data.

## Area guides

| Area | Start with | Use it for |
| --- | --- | --- |
| Memory bridge and native overlay | [memory-helper/README.md](memory-helper/README.md) | Process attachment, game offsets, bridge commands, loader, overlay, and native builds |
| Archipelago integration | [python-client/ARCHITECTURE.md](python-client/ARCHITECTURE.md) | Room lifecycle, inventory reconciliation, gameplay checks, packaging, and tests |
| User setup and operation | [python-client/README.md](python-client/README.md) | Build, install, commands, safety notes, and diagnostics |

## Contract boundaries

- The supported game process is `MomodoraRUtM`, with the 1.07 image size checked by both the C# attachment and native loader. Addresses and layouts are build-specific; see [GameMemory.cs](memory-helper/GameMemory.cs) and [Sources107.cs](memory-helper/Sources107.cs).
- The bridge is a loopback TCP line protocol on port `43807`, which accepts requests only after the client and bridge confirm the same release version from [VERSION](VERSION). Python transport lives in [bridge.py](python-client/bridge.py). [MemoryHost.cs](memory-helper/MemoryHost.cs) dispatches requests and formats replies.
- [GameMemory.Shops.cs](memory-helper/GameMemory.Shops.cs) owns native shop transactions. [GameMemory.PickupLabels.cs](memory-helper/GameMemory.PickupLabels.cs) owns native pickup overrides. Both use process-lifetime text buffers in [GameMemory.LabelBuffers.cs](memory-helper/GameMemory.LabelBuffers.cs).
- The Launcher enables gameplay sync at startup. [bridge.py](python-client/bridge.py) gates all Launcher bridge sessions. The optional `/gameplay_sync off` command drains the active session, restores temporary overrides, and pauses game reads and writes for vanilla-save inspection.
- Native pickup labels use the same Archipelago scout data as shop prompts. The gameplay watcher sends the current room’s uncollected placements through `pickup-labels` so the bridge can preload the game’s pickup dialogue and regular pickup sprite frames. The bridge returns the source IDs actually patched, allowing the watcher to send a reward toast if a detected pickup had no native label. Relabeled Ivory Bug pickups use the native plain-text dialogue case to omit the native count suffix.
- Shop placement names and item flags flow from Archipelago scouts through [gameplay.py](python-client/gameplay.py) to the bridge's `shop-set` request. The shop title uses a one-letter classification and the second-page purchase prompt spells it out. While the dialogue is open, `shop-label` repairs text and `shop-hold` supplies temporary sold-out placeholders. The client clears those placeholders on dialogue close.
- The gameplay snapshot carries player form so the Archipelago client can send the first transformation message.
- The overlay receives bounded loopback UDP messages on port `43808` with optional RGB spans; the sender and renderer are [toasts.py](python-client/toasts.py) and [MomodoraOverlay.cpp](memory-helper/MomodoraOverlay.cpp).
- Door flag repairs for keys already in inventory are audited without showing an item restore toast.
- The overlay displays a startup toast using the mod version in [VERSION](VERSION). The APWorld build uses the same version in its metadata. The Launcher client sends a separate toast after the bridge confirms game attachment.
- [build.sh](build.sh) on Linux and [build.bat](build.bat) on Windows invoke the shared root orchestrator [build.py](build.py). It builds the managed bridge and native startup proxy through [build_artifacts.py](memory-helper/build_artifacts.py), then packages the upstream world rules with this Python client and tracker web assets. Packaging removes the stale Crest Fragment - Dash requirement from Bellflower - Karst City and assigns the Cinder-side Whiteleaf vitality fragment to Cinder Chambers logic; see [ARCHITECTURE.md](python-client/ARCHITECTURE.md). Artifacts go to `memory-helper/out/`, `python-client/out/`, and root `out/`. The upstream checkout is the source for world rules, subject to these documented packaging corrections.
- The Memory Bridge keeps item IDs and remaining uses aligned when editing inventory. It also repairs equipped uses for unlimited-use deliveries using the 1.07 item data. A guarded, manual Garden Key flag-clear command supports live-memory diagnosis and is not part of normal polling.
- Python game integration is divided by ownership: [bridge.py](python-client/bridge.py) owns the TCP handshake and framed transport, [inventory.py](python-client/inventory.py) owns reconciliation and polling, [munny.py](python-client/munny.py) owns team-and-slot balance state, [item_policy.py](python-client/item_policy.py) owns managed item membership, [diagnostics.py](python-client/diagnostics.py) owns status and audit output, and [game_snapshot.py](python-client/game_snapshot.py) owns gameplay observation decoding. [game.py](python-client/game.py) is retained as a compatibility facade for older imports.
- Launcher command presentation is isolated in [commands.py](python-client/commands.py); [archipelago_client.py](python-client/archipelago_client.py) owns room lifecycle and shared context state rather than command parsing.

## Checks

- Python behavior tests: `python3 -m unittest discover -s python-client -p 'test_*.py'`
- APWorld integration fixture and disposable-room procedure: [python-client/test-room/README.md](python-client/test-room/README.md)
- The process-memory path requires a compatible Windows/Wine game process for live validation. Static Python tests do not verify game offsets or live writes.

The Momodora status panel lives in the standard Archipelago window. It combines Archipelago room state, gameplay events, and the inventory watcher's bridge observations. The [installation guide](python-client/INSTALL.md) ships in the release ZIP alongside the matching APWorld and bridge. The native startup proxy is built separately.

The client also serves a browser [Item Tracker](python-client/README.md#momodora-rutm-archipelago-tracker).
It pins the connected slot’s checks to game rooms and evaluates the APWorld’s rules against the slot inventory.

## Reading and changing the code

Start at the file header to see which component owns the state and where its
inputs come from. Function comments describe the contract at the call site.
Read inline notes around bridge requests, polling decisions, and map updates
before changing their order. Those notes explain dependencies on live game
state, server acknowledgements, and browser state that the function signatures
cannot express.
