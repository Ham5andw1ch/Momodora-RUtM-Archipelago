# Codebase map

This project connects Momodora: Reverie Under the Moonlight 1.07 to an Archipelago room. The Python side owns room state and gameplay policy; the C# side is the narrow Windows-process memory boundary. Start here, then follow the area guide that matches the work.

Both clients use the game watcher to sync the live munny balance with room data
storage. The server stores one balance per team and slot. The memory bridge
reads the live balance and restores it when a save loads or the player respawns.

For rooms generated with Save Sync, the Launcher client keeps newly observed
checks in memory and keeps munny gains and spending local until the game reports a bell save. The inventory watcher
reconciles local randomized rewards during that interval, and the bridge
checks the live save state before applying inventory changes.

## Runtime flow

```mermaid
flowchart LR
    Room[Archipelago server]
    AP[Python Archipelago client]
    CLI[Optional terminal client]
    Watch[Inventory and gameplay watchers]
    Bridge[C# memory bridge<br/>127.0.0.1:43807]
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

The live tracker reports position and stores visited rooms in Archipelago by team and slot. The browser defaults to explored rooms and their checks. The standalone preview serves the same view with sample data.

## Area guides

| Area | Start with | Use it for |
| --- | --- | --- |
| Memory bridge and native overlay | [memory-helper/README.md](memory-helper/README.md) | Process attachment, game offsets, bridge commands, loader, overlay, and native builds |
| Archipelago integration | [python-client/ARCHITECTURE.md](python-client/ARCHITECTURE.md) | Room lifecycle, inventory reconciliation, gameplay checks, packaging, and tests |
| User setup and operation | [python-client/README.md](python-client/README.md) | Build, install, commands, safety notes, and diagnostics |

## Contract boundaries

- The supported game process is `MomodoraRUtM`, with the 1.07 image size checked by both the C# attachment and native loader. Addresses and layouts are build-specific; see [GameMemory.cs](memory-helper/GameMemory.cs) and [Sources107.cs](memory-helper/Sources107.cs).
- The bridge is a loopback TCP line protocol on port `43807`, which accepts requests only after the client and bridge confirm the same release version from [VERSION](VERSION). Python requests are implemented in [game.py](python-client/game.py); dispatch and response formatting are in [MemoryHost.cs](memory-helper/MemoryHost.cs).
- Native pickup labels use the same Archipelago scout data as shop prompts. The gameplay watcher sends the current room’s uncollected placements through `pickup-labels` so the bridge can preload the game’s pickup dialogue and regular pickup sprite frames. The bridge returns the source IDs actually patched, allowing the watcher to send a reward toast if a detected pickup had no native label. Relabeled Ivory Bug pickups use the native plain-text dialogue case to omit the native count suffix.
- Shop placement names and item flags flow from Archipelago scouts through [gameplay.py](python-client/gameplay.py) to the bridge's `shop-set` request. The shop title uses a one-letter classification and the second-page purchase prompt spells it out. While the dialogue is open, `shop-label` repairs text and `shop-hold` supplies temporary sold-out placeholders. The client clears those placeholders on dialogue close.
- The gameplay snapshot carries player form so the Archipelago client can send the first transformation message.
- The overlay receives bounded loopback UDP messages on port `43808` with optional RGB spans; the sender and renderer are [toasts.py](python-client/toasts.py) and [MomodoraOverlay.cpp](memory-helper/MomodoraOverlay.cpp).
- Door flag repairs for keys already in inventory are audited without showing an item restore toast.
- The overlay displays a startup toast using the mod version in [VERSION](VERSION). The APWorld build uses the same version in its metadata. The Launcher client sends a separate toast after the bridge confirms game attachment.
- [build.sh](build.sh) on Linux and [build.bat](build.bat) on Windows invoke the shared root orchestrator [build.py](build.py). It builds the managed bridge and native startup proxy through [build_artifacts.py](memory-helper/build_artifacts.py), then packages the upstream world rules with this Python client and tracker web assets. Artifacts go to `memory-helper/out/`, `python-client/out/`, and root `out/`. The upstream checkout is the authoritative source for the world rules.
- The memory bridge keeps item IDs and remaining uses aligned when editing inventory. It also repairs equipped uses for unlimited-use deliveries using the 1.07 item data.

## Checks

- Python behavior tests: `python3 -m unittest discover -s python-client -p 'test_*.py'`
- APWorld integration fixture and disposable-room procedure: [python-client/test-room/README.md](python-client/test-room/README.md)
- The process-memory path requires a compatible Windows/Wine game process for live validation. Static Python tests do not verify game offsets or live writes.

The Momodora status panel lives in the standard Archipelago window. It combines Archipelago room state, gameplay events, and the inventory watcher's bridge observations. The [beta setup guide](python-client/BETA_SETUP.md) ships in the release ZIP alongside the matching APWorld and bridge. The native startup proxy is built separately.

The client also serves a live browser [progress map](python-client/README.md#live-progress-map).
It pins the connected slot’s checks to game rooms and evaluates the APWorld’s rules against the slot inventory.
