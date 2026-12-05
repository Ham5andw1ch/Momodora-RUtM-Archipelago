# Momodora Feature-Parity Goals

## Remaining work

- **Support older game builds.** The bridge and loader currently accept only the Momodora 1.07 executable image. Add validated offset tables and version dispatch for 1.05/1.06 if those versions are required. [`GameMemory.cs:25-43`](memory-helper/GameMemory.cs#L25)

- **Complete room-specific gameplay safeguards.** The upstream mod has special logic for locked-door states, the green-leaf room, Lubella's cat-form escape, and the transformation message. The Python implementation currently covers generic source checks, Bellflower, shops, DeathLink, fast-kill, and victory handling, but not all of those specialized behaviors. [`gameplay.py:130-136`](python-client/gameplay.py#L130) [`Randomizer.cs:596-688`](../MomodoraArchipelagoRandomizer/Mod/Randomizer.cs#L596) [`Randomizer.cs:1141-1152`](../MomodoraArchipelagoRandomizer/Mod/Randomizer.cs#L1141)

- **Finish shop parity.** Verify a sold-out entry at a second merchant that shares the same location. Retest that sold-out tokens are absent from the equipment menu before and after the shop dialogue while staying in the merchant's room. The upstream Pocket Incensory ban and exact native item presentation remain open. Keep the game's prices. [Shop watcher](python-client/gameplay.py#L189) [Upstream shop handling](../MomodoraArchipelagoRandomizer/Mod/Randomizer.cs#L739)

- **Verify every location type in a live game.** Generic source-delta detection is implemented, but full parity still needs live testing for all 83 mapped sources, especially transient, positional, no-hit, leaf, vitality, bug, and boss-related checks. [`gameplay.py:121-136`](python-client/gameplay.py#L121) [`Sources107.cs:19-108`](memory-helper/Sources107.cs#L19)

- **Validate all item side effects and persistence cases.** Inventory reconciliation supports managed active, passive, key, counter, charge, vitality, and crest items, but fresh-save loading, equipment slots, save reloads, and vanilla-only items still require regression coverage against the real game. [`GameMemory.cs:403-501`](memory-helper/GameMemory.cs#L403)

- **Expand the automated and live test matrix.** Unit tests cover bridge framing, inventory reconciliation, item-pool coverage, and toast packets. Remaining confidence requires disposable-room tests plus live-game checks for every location category, shop purchase/reload behavior, death handling, goal variants, overlay resets, and game restart/reconnect behavior. [`test_game.py:1-180`](python-client/test_game.py#L1) [`test_slot.py:102-160`](python-client/test_slot.py#L102)

## Shop progress

- **Implemented in `b456eac`.** Randomized stock uses the short **Archipelago Item** title. The second page shows the scouted item name and its recipient when the item goes to another slot. Temporary inventory tokens mark checked locations as sold out, including locations stocked by more than one merchant.
- **Live check.** The shop text displayed in Momodora 1.07. After the reload fix, the player reported that the shop seemed to work when retested. The player confirmed a successful shop purchase and verified that the game blocked a sold-out purchase without changing currency or location checks.
- **Simulated checks.** Covered purchase receipts, shared stock, full inventory, cleanup retries, and rebuilding shop state after a save reload. The remaining live sold-out and cleanup checks are listed above.

## Priority

Verify sold-out stock across two merchants that share a location during the next full solo randomizer run. Karst City's shop shares stock with Forlorn Monastery (source 9) and Cinder Chambers (source 10). Test the final boss goal during that run as well.

## Live gameplay findings

- The Karst Crest gate opened after all four Archipelago crest fragments arrived.
- A delivered Cat Sphere could be equipped, but displayed undefined uses and could not transform the player. The bridge adds the entry without initializing its charges, and the upstream mod does not document a charge address. Compare against a native Cat Sphere acquisition in 1.07 before adding charge writes.
- The Karst City shop's sold-out placeholders appeared as Archipelago Items in the equipment menu. Live inventory logs confirmed that all three disappeared in the adjacent room and were recreated on re-entry. Cleanup passed for that transition. The client now inserts sold-out placeholders only during shop dialogue and clears them once it closes. The equipment-menu retest is pending.

## Disposable AP test server

Use the launcher-enabled `momo4.apworld`, stage both test YAML files in a directory by themselves, and generate the fixture with item plando and seed `10408`:

```sh
python -O Generate.py --seed 10408 --plando items \
  --player_files_path /path/to/staged-yamls --outputpath /path/to/output
python MultiServer.py /path/to/output/AP_SEED.zip \
  --host 127.0.0.1 --port 38281 --disable_save
```

The `-O` flag is required by the upstream world fixture, and `--disable_save` makes restarting the server reset checks and deliveries. Connect the game client to `ws://127.0.0.1:38281` as `MomodoraTest`. The full procedure and scenario commands are in [`python-client/test-room/README.md`](python-client/test-room/README.md#L7).
