# Disposable Momodora test room

`MomodoraTest` is the slot to play in the real Momodora RUtM Client. `TestHarness`
is a second Momodora slot driven by `test_slot.py`. The fixture uses item
plando to send fixed items from TestHarness to MomodoraTest.

## Generate and host

Use Archipelago with the launcher-enabled `momo4.apworld` installed. Generate
with both YAML files staged in a directory by themselves, with **items plando enabled** and seed **10408**. For a
source install:

```sh
python Generate.py --seed 10408 --plando items --player_files_path /path/to/staged-yamls --outputpath /path/to/output
python MultiServer.py /path/to/output/AP_SEED.zip --host 127.0.0.1 --port 38281 --disable_save
```

`--disable_save` makes a server restart reset all checks and deliveries.
Close the server normally to end a test.

For a Save Sync test, add `save_sync: true` to the Momodora options in the
staged `MomodoraTest.yaml` before generating. Pick up the first Bellflower
and verify the panel shows a Temporary Check and the vanilla
Bellflower disappears after the pickup dialogue. Die before saving and
verify the pickup reappears and TestHarness has received nothing.
Pick it up again in the same game session after respawning, save at a bell,
and verify the server confirms that check
and TestHarness receives Astral Charm. For a local reward, verify that the
scouted item is usable before saving, disappears on death, and remains
available if you save before dying. For munny, record the balance at a
bell, then earn or spend some and die before saving. The balance should
return to its bell value, and an unsaved shop check should still be
available. Repeat and save to verify the new balance persists on reload.

## Run a recovery test

Connect the real client to `ws://127.0.0.1:38281` as `MomodoraTest`.
From the standalone project root, with the Python requirements installed:

```sh
python3 python-client/test_slot.py list --missing
python3 python-client/test_slot.py scout @all
python3 python-client/test_slot.py check @equipment
python3 python-client/test_slot.py check @counters
```

The equipment batch contains Dash, Red Ring, and Monastery Key. The counters
batch contains two Bellflowers, one Ivory Bug, and one Vitality Fragment.
Each command prints JSON. For other rooms, pass `--address` and `--slot`
before the subcommand and use location IDs or full names. Repeating a check
returns its acknowledged state without sending it a second time.

For a live delivery test, connect Momodora RUtM Client before running the check
commands. For catch-up, send the checks while that client is disconnected,
then connect. Inventory sync starts automatically. To test save persistence,
compare `/received` and `/game` before and after saving at a bell and reloading.
For a fresh-save test, stay connected to the same room and load a blank slot.
The inventory diagnostics record what the game exposes during each transition.

## Operator-driven scenarios

The operator runs these commands while the player stays in Momodora:

- `test_slot.py prepare fresh` verifies the equipment placements, then queues
  them before the player loads a new save.
- `test_slot.py prepare existing` verifies and queues the counter items before
  the player loads an existing save.
- `test_slot.py status` reads the play slot's server-confirmed checks and
  delivery history through a read-only tracker connection.

For the fresh-save persistence test, start the game at the title screen,
connect as MomodoraTest, and create a new save. Check
for the equipment in the inventory, save at a bell, then turn sync off before
reloading that same save. This makes any missing persisted items visible.
For the existing-save test, keep the save from the first scenario as the
baseline before the operator queues the counter batch.

The status command supplies the server-side observation for the outbound
check test below.

## First outbound pickup test

Use the fixture generated from both current YAML files. The first Bellflower
picked up by **MomodoraTest** in room 25 is assigned to **TestHarness** as
Astral Charm. Connect as MomodoraTest and start a throwaway save before entering the
pickup room. Gameplay checks and inventory sync start automatically. Wait for the
client to be ready before touching the Bellflower. The native pickup message
should show **Got (Progression) Astral Charm for TestHarness**. After the pickup
dialogue closes, the client should
report one server acknowledgment, the harness should receive Astral Charm,
and the received pickup should not leave native Bellflower charges behind.

## Check the launcher panel

Keep the same room running while you return to Momodora's title screen and load a different throwaway save. Check that the panel moves from ready to waiting for a save, then through inventory reconciliation back to a connection line without a pending action. The room's confirmed count and the last confirmation seen in the client should persist. Disconnect and reconnect from the launcher without closing it to verify the same room progress and fresh item history. Use **Details** to see the bridge build and inventory sync state.


## Test the Return Charm

Use a disposable save with the Steam 1.07 startup proxy installed. Open
Equipment and equip the Return Charm in an active slot. Walk into another
room, close any menus, select the charm, and press the normal use-item button.
Check that the player arrives at the opening forest (room 21), can move in
human form, and retains their items and progress. Walk out and use it again
to verify unlimited uses. Repeat from cat form in the Lubella escape room.
Reopen Equipment and reload the save to check for duplicate charms.
