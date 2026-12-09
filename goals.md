# Momodora Feature-Parity Goals

## Remaining work

- **Complete room-specific gameplay safeguards.** The upstream mod has special logic for locked-door states, the green-leaf room, and Lubella's cat-form escape. The Python implementation currently covers generic source checks, Bellflower, shops, DeathLink, fast-kill, and victory handling, but not all of those specialized behaviors. [`gameplay.py:130-136`](python-client/gameplay.py#L130) [`Randomizer.cs:596-688`](../MomodoraArchipelagoRandomizer/Mod/Randomizer.cs#L596)

- **Finish shop parity.** Verify that the abbreviated title and full purchase prompt fit in the native shop UI, including a long item name and a remote recipient. Exact native item presentation remains open. Keep the game's prices. [Shop watcher](python-client/gameplay.py#L194) [Upstream shop handling](../MomodoraArchipelagoRandomizer/Mod/Randomizer.cs#L739)

- **Verify the remaining locations in a live game.** The any% run exercised most checks and the progression logic worked through the run. The player estimated that roughly nine locations were skipped. Identify and test the skipped checks. [`gameplay.py:121-136`](python-client/gameplay.py#L121) [`Sources107.cs:19-108`](memory-helper/Sources107.cs#L19)

- **Validate all item side effects and persistence cases.** Inventory reconciliation supports managed active, passive, key, counter, charge, vitality, and crest items, but fresh-save loading, equipment slots, save reloads, and vanilla-only items still require regression coverage against the real game. [`GameMemory.cs:403-501`](memory-helper/GameMemory.cs#L403)

- **Expand the automated and live test matrix.** Unit tests cover bridge framing, inventory reconciliation, item-pool coverage, and toast packets. Remaining confidence requires disposable-room tests plus live-game checks for every location category, shop purchase/reload behavior, death handling, goal variants, overlay resets, and game restart/reconnect behavior. [`test_game.py:1-180`](python-client/test_game.py#L1) [`test_slot.py:102-160`](python-client/test_slot.py#L102)

- **Show “Meow” once per seed for each player slot.** Store whether the notification has fired in the room’s Archipelago data storage. Read that value on connect so reconnecting or restarting the client does not repeat the notification. Track it independently of location checks.

## Tighter integration

- **Investigate preserving the vanilla Fresh Spring Leaf interaction.** The standalone client reports the check on room entry when an early leaf grant has already set the pool flag. Upstream LiveSplit rewrites the shared flag based on player position so the spring interaction can trigger the check. Investigate whether the standalone client can preserve that interaction when the player already has the leaf. [Standalone check handling](python-client/gameplay.py#L180) [Upstream spring handling](../MomodoraArchipelagoRandomizer/Mod/Randomizer.cs#L666)
- **Investigate bugged pickups at check locations.** Start with Soft Tissue and Cinder Key, which already have room-entry fallbacks. Reproduce cases where receiving the vanilla item early hides the pickup or sets its flag. Investigate whether the pickup can remain available until the player interacts with it, while preserving the granted item and preventing duplicate checks across reloads. [Current pickup fallbacks](python-client/gameplay.py#L174)
- **Correct the native item pickup display.** Show the randomized reward in the in-game pickup message, including the recipient for remote items. Investigate whether LiveSplit's room-entry rewrite of pickup text can be adapted to the standalone client. [Upstream pickup text handling](../MomodoraArchipelagoRandomizer/Mod/Randomizer.cs#L233)

## Shop progress

- **Implemented in `b456eac` and `8e583a1`.** Scouted stock prefixes **Archipelago Item** with **(P)**, **(U)**, **(T)**, or **(F)**. The second page shows **Purchase:** followed by the full classification, the item name, and the recipient for remote items. Temporary inventory tokens mark checked locations as sold out, including locations stocked by more than one merchant.
- **Live check.** The shop text displayed in Momodora 1.07. After the reload fix, the player reported that the shop seemed to work when retested. The player confirmed a successful shop purchase and verified that the game blocked a sold-out purchase without changing currency or location checks.
- **Simulated checks.** Covered purchase receipts, shared stock, full inventory, cleanup retries, and rebuilding shop state after a save reload. Payload checks covered all four classifications and purchase wording for local, remote, and unscouted stock.

- **Fallback if sold-out placeholders cause problems.** Label checked stock **Sold Out** and refund the full munny price if a player attempts to buy it. Discard the purchase reward and avoid sending a duplicate check.

## Priority

Test the locations skipped by the any% run and verify the final boss goal report.

## Live gameplay findings

- Shared sold-out stock worked at the second merchant. Pocket Incensory appeared as ordinary standalone store stock outside the randomized checks.
- The any% run exercised most item checks and the player reported that progression logic worked. Roughly nine locations were skipped by the player's estimate.
- Toasts behaved as expected during live play. The player mentioned one optional change without specifying it.

- The Karst Crest gate opened after all four Archipelago crest fragments arrived.
- A delivered Cat Sphere displayed undefined uses and could not transform the player. The bridge now mirrors the native 1.07 inventory uses list and restores the unlimited-use value for affected items, including those already equipped. Verify repeated Cat Sphere transformations and save reload in a live room.
- The Karst City shop's sold-out placeholders appeared as Archipelago Items in the equipment menu. Live inventory logs confirmed that all three disappeared in the adjacent room and were recreated on re-entry. Cleanup passed for that transition. The client now inserts sold-out placeholders only during shop dialogue and clears them once it closes. The player reported no leftover placeholders during normal play. A dedicated same-room equipment-menu check was not reported.
- The in-game overlay rendered all four Archipelago item colors and both player colors during a smoke test of `cfe5823`. Screenshot pixel values matched the palette exactly, and all four synthetic toasts cleared after the display interval.

## Tracker goals

- **Improve the tracker layout.** Make the map, location details, and controls easier to scan and use.
- **Report the current room live.** Publish each player's current game room to Archipelago data storage when it changes so the tracker can show where that player is.
- **Persist explored rooms.** Store each player's visited rooms in Archipelago data storage so the tracker can show exploration progress across reconnects and client restarts.

### Stretch goals

- **Show the player's position within the room.** Report live X/Y coordinates relative to the current screen and display the player on the tracker map.
- **Route to a goal from the player's current position.** Use the current position and known access rules to show a route to the selected goal.
- **Improve NPC interaction logic.** Account for conversations and any requirements or progression changes tied to them when evaluating access.

## Disposable AP test server

Use the launcher-enabled `momo4.apworld`, stage both test YAML files in a directory by themselves, and generate the fixture with item plando and seed `10408`:

```sh
python -O Generate.py --seed 10408 --plando items \
  --player_files_path /path/to/staged-yamls --outputpath /path/to/output
python MultiServer.py /path/to/output/AP_SEED.zip \
  --host 127.0.0.1 --port 38281 --disable_save
```

The `-O` flag is required by the upstream world fixture, and `--disable_save` makes restarting the server reset checks and deliveries. Connect the game client to `ws://127.0.0.1:38281` as `MomodoraTest`. The full procedure and scenario commands are in [`python-client/test-room/README.md`](python-client/test-room/README.md#L7).
