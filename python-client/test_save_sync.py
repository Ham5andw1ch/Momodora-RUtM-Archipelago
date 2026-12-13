import sys
from base64 import b64decode
from contextlib import asynccontextmanager
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import game
from bridge import GameplaySync


def load_gameplay():
    # Gameplay only needs AP item classifications and location names for these tests.
    classifications = SimpleNamespace(progression=1, useful=2, trap=4)
    locations = {"Bellflower": SimpleNamespace(code=0), "Shop": SimpleNamespace(code=8)}
    dependencies = {
        "BaseClasses": SimpleNamespace(ItemClassification=classifications),
        "test_world.game": game,
        "test_world.Locations": SimpleNamespace(get_all_locations=lambda: locations),
    }
    spec = spec_from_file_location("test_world.gameplay", Path(__file__).with_name("gameplay.py"))
    module = module_from_spec(spec)
    with patch.dict(sys.modules, {**dependencies, spec.name: module}):
        spec.loader.exec_module(module)
    return module


gameplay = load_gameplay()


class SaveSyncTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ctx = SimpleNamespace(
            world_settings={"save_sync": 1}, slot=1, server=True, base_offset=100,
            room_scope=lambda: ("room", 0, 1), gameplay_sync=GameplaySync(self.open_bridge),
            missing_locations={100, 108, 183}, checked_locations=set(),
            earned_items=lambda: [], send_msgs=AsyncMock(), toast_location=lambda location: None,
            locations_info={100: SimpleNamespace(item=105, player=2, flags=1), 108: SimpleNamespace(item=104, player=1)},
            item_names=SimpleNamespace(lookup_in_slot=lambda *_: "Astral Charm"), player_names={2: "TestHarness"},
            items_received=[], slot_concerns_self=lambda player: player == 1,
            publish_room=AsyncMock(), munny=None, inventory_watcher=SimpleNamespace(bridge_writable=True),
            show_toast=Mock(),
        )
        self.watcher = gameplay.Gameplay(self.ctx, lambda message: None)
        self.reports = []
        self.watcher.report = self.reports.append
        self.game = AsyncMock()
        self.pickup_response = None

    @asynccontextmanager
    async def open_bridge(self):
        yield self.game

    async def poll(self, *, saves=2, deaths=0, health=5, sources="", loaded=True, process=123, munny=40, room=25, room_sources="0"):
        payload = f"{room}|{saves}|{deaths}|{health}|0|False|{sources}|0|{room_sources}|0|{process}"
        replies = {"in-game": str(loaded), "gameplay": payload, "shop-stock": "",
                   "gameplay save-sync": f"{payload}|{munny}",
                   f"restore-munny {munny} {deaths} 40 {process} {saves}": "True"}
        def reply(request):
            if request.startswith("pickup-labels "):
                if self.pickup_response is not None:
                    return self.pickup_response
                return "True|" + ",".join(entry.split(":", 1)[0] for entry in request.split()[2:])
            return replies[request]

        self.game.request.side_effect = reply
        await self.watcher.poll()

    async def test_tracker_receives_exact_room_and_clears_at_title_screen(self):
        await self.poll(room=0)
        await self.poll(room=183)
        await self.poll(loaded=False)
        self.assertEqual([call.args for call in self.ctx.publish_room.await_args_list],
                         [(0,), (183,), (None,)])

    async def test_native_pickup_text_preloads_and_clears_when_sync_pauses(self):
        await self.poll()
        request = next(call.args[0] for call in self.game.request.await_args_list
                       if call.args[0].startswith("pickup-labels "))
        command, room, entry = request.split()
        source, icon, encoded = entry.split(":")
        self.assertEqual((command, room, source, icon), ("pickup-labels", "25", "0", "-1"))
        self.assertEqual(b64decode(encoded).decode(), "Got (Progression) Astral Charm for TestHarness")

        await self.ctx.gameplay_sync.set_enabled(False, self.watcher.pause)
        self.game.request.assert_any_await("pickup-labels -1")
        self.game.request.reset_mock()
        await self.poll(sources="0")
        self.game.request.assert_not_awaited()
        self.assertFalse(self.watcher.temporary_checks)

        await self.ctx.gameplay_sync.set_enabled(True, self.watcher.pause)
        await self.poll(sources="0")
        self.game.request.assert_any_await("gameplay")
        self.assertFalse(self.watcher.temporary_checks)

    async def test_pause_restores_shop_before_allowing_vanilla_play(self):
        self.watcher.shop_stock[8] = (3, 19, "label", False)
        self.watcher.shop_process = 123
        self.watcher.temporary_checks.add(108)
        self.watcher.pending_checks.add(100)
        self.watcher.linked_death = "TestHarness"
        self.game.request.side_effect = lambda request: "123" if request == "pid" else "True"

        await self.ctx.gameplay_sync.set_enabled(False, self.watcher.pause)

        self.game.request.assert_any_await("shop-set 8 19 3")
        self.game.request.assert_any_await("shop-clear 19")
        self.assertFalse(self.watcher.shop_stock)
        self.assertFalse(self.watcher.temporary_checks)
        self.assertEqual(self.watcher.pending_checks, {100})
        self.assertIsNone(self.watcher.linked_death)

    async def test_pause_skips_shop_writes_after_process_restart(self):
        self.watcher.shop_stock[8] = (3, 19, "label", False)
        self.watcher.shop_process = 123
        self.game.request.return_value = "456"

        await self.ctx.gameplay_sync.set_enabled(False, self.watcher.pause)

        self.game.request.assert_awaited_once_with("pid")
        self.assertFalse(self.watcher.shop_stock)

    async def test_native_pickup_text_reports_deferred_bridge_write_once(self):
        self.game.request.side_effect = lambda request: (
            "False|" if request.startswith("pickup-labels ") else
            {"in-game": "True", "gameplay": "25|2|0|5|0|False||0|0|0|123",
             "gameplay save-sync": "25|2|0|5|0|False||0|0|0|123|40"}.get(request, "True")
        )
        sample = gameplay.Snapshot.parse("25|2|0|5|0|False||0|0|0|123")

        await self.watcher.update_pickup_labels(self.game, sample)
        await self.watcher.update_pickup_labels(self.game, sample)

        self.assertEqual(self.reports, ["Native pickup text deferred by the memory bridge."])

    async def test_native_pickup_text_reports_missing_scout_data(self):
        self.ctx.locations_info.pop(100)
        sample = gameplay.Snapshot.parse("25|2|0|5|0|False||0|0|0|123")

        await self.watcher.update_pickup_labels(self.game, sample)

        self.assertEqual(self.reports, ["Native pickup text waiting for Archipelago scout data."])
        self.game.request.assert_not_awaited()

    async def test_pickup_without_native_label_uses_toast_fallback(self):
        self.pickup_response = "False|"

        await self.poll()
        await self.poll(sources="0")

        self.ctx.show_toast.assert_called_once_with("Got (Progression) Astral Charm for TestHarness")

    async def test_pickup_with_native_label_does_not_duplicate_toast(self):
        await self.poll()
        await self.poll(sources="0")

        self.ctx.show_toast.assert_not_called()

    async def test_pickup_skipped_by_bridge_uses_toast_fallback(self):
        self.pickup_response = "True|"

        await self.poll()
        await self.poll(sources="0")

        self.ctx.show_toast.assert_called_once_with("Got (Progression) Astral Charm for TestHarness")

    async def test_confirmed_pickup_reloads_with_checked_label_and_archipelago_icon(self):
        self.ctx.checked_locations.add(100)
        self.ctx.missing_locations.remove(100)
        self.ctx.locations_info.pop(100)

        await self.poll()
        request = next(call.args[0] for call in self.game.request.await_args_list
                       if call.args[0].startswith("pickup-labels "))
        source, icon, encoded = request.split()[2].split(":")
        self.assertEqual((source, icon), ("0", "-1"))
        self.assertEqual(b64decode(encoded).decode(), "Location Already Checked")

        await self.poll(sources="0")
        self.ctx.send_msgs.assert_not_awaited()

    async def test_native_pickup_text_stays_loaded_until_room_exit(self):
        await self.poll(room=39, room_sources="39")
        self.ctx.missing_locations.add(139)
        self.ctx.locations_info[139] = SimpleNamespace(item=105, player=1, flags=1)
        await self.poll(room=39, room_sources="39")
        self.assertEqual(self.watcher.pickup_label_room, 39)
        request = next(call.args[0] for call in self.game.request.await_args_list
                       if call.args[0].startswith("pickup-labels "))
        self.assertEqual(request.split()[2].split(":")[:2], ["39", "5"])

        self.game.request.reset_mock()
        await self.poll(room=39, room_sources="39", sources="39")
        self.assertFalse(any(call.args[0].startswith("pickup-labels ")
                             for call in self.game.request.await_args_list))
        self.assertEqual(self.watcher.pickup_label_room, 39)

        await self.poll(room=40, room_sources="", sources="39")
        self.game.request.assert_any_await("pickup-labels 40")
        self.assertIsNone(self.watcher.pickup_label_room)

    async def test_field_and_shop_checks_wait_for_bell_then_retry_until_acknowledged(self):
        await self.poll()
        self.assertEqual(self.watcher.trim_guard(), "123|2|0|")
        await self.poll(sources="0")
        self.watcher.queue_check(8)
        self.assertTrue(self.watcher.shop_sold_out(108))
        self.assertEqual(self.watcher.trim_guard(), "123|2|0|0")
        self.assertEqual(self.watcher.temporary_items(), [4])
        self.ctx.send_msgs.assert_not_awaited()

        await self.poll(saves=3, sources="0")
        checks = [{"cmd": "LocationChecks", "locations": [100, 108]}]
        self.ctx.send_msgs.assert_awaited_once_with(checks)
        self.assertEqual(self.watcher.trim_guard(), "123|3|0|0")
        self.assertEqual(self.watcher.temporary_items(), [4])
        self.watcher.next_send = 0
        await self.poll(saves=3, sources="0")
        self.ctx.send_msgs.assert_awaited_with(checks)

        self.ctx.checked_locations.update({100, 108})
        self.ctx.missing_locations.difference_update({100, 108})
        await self.poll(saves=3, sources="0")
        self.assertEqual(self.watcher.trim_guard(), "123|3|0|0")
        self.assertEqual(self.ctx.send_msgs.await_count, 2)
        self.assertEqual(self.watcher.temporary_items(), [4])
        self.ctx.items_received.append(SimpleNamespace(item=104, player=2, location=108))
        self.assertEqual(self.watcher.temporary_items(), [4])
        self.ctx.items_received.append(SimpleNamespace(item=104, player=1, location=108))
        self.assertEqual(self.watcher.temporary_items(), [])

    async def test_death_title_and_process_change_discard_only_temporary_checks(self):
        for rollback in ({"deaths": 1, "health": 0}, {"loaded": False}, {"process": 456}):
            with self.subTest(rollback=rollback):
                self.watcher.reset_world(self.ctx.room_scope())
                await self.poll()
                await self.poll(sources="0")
                self.watcher.queue_check(8)
                await self.poll(**rollback)
                self.assertFalse(self.watcher.temporary_checks)
                self.assertFalse(self.watcher.shop_sold_out(108))
                self.assertFalse(self.watcher.temporary_items())
        self.ctx.send_msgs.assert_not_awaited()

    async def test_bell_after_death_sends_queue_when_death_counter_resets(self):
        await self.poll(deaths=1)
        await self.poll(deaths=1, sources="0")
        self.assertEqual(self.watcher.temporary_checks, {100})
        self.ctx.send_msgs.assert_not_awaited()

        await self.poll(saves=3, deaths=0, sources="0")

        self.assertFalse(self.watcher.temporary_checks)
        self.ctx.send_msgs.assert_awaited_once_with([{"cmd": "LocationChecks", "locations": [100]}])

    async def test_death_counter_reset_without_bell_discards_queue(self):
        await self.poll(deaths=1)
        await self.poll(deaths=1, sources="0")
        await self.poll(deaths=0)
        self.assertFalse(self.watcher.temporary_checks)
        self.ctx.send_msgs.assert_not_awaited()

    async def test_default_sends_checks_before_saving(self):
        self.ctx.world_settings.clear()
        await self.poll()
        await self.poll(sources="0")
        self.ctx.send_msgs.assert_awaited_once_with([{"cmd": "LocationChecks", "locations": [100]}])

    async def test_inventory_replaces_vanilla_pickup_with_local_placement_only(self):
        await self.poll()
        await self.poll(sources="0")
        inventory = {4: 1}
        watchers = game.GameWatcher(
            self.ctx.earned_items, lambda message: None, lambda: True,
            managed_items=lambda: {4, 5}, trim_guard=self.watcher.trim_guard,
            temporary_items=self.watcher.temporary_items,
        )

        async def request(command):
            name, *fields = command.split()
            if name == "trim-inventory":
                desired, managed, guard = fields
                self.assertEqual(guard, self.watcher.trim_guard())
                counts = dict(pair.split(":") for pair in desired.split(",") if pair != "-")
                for item in map(int, managed.split(",")):
                    if str(item) not in counts:
                        inventory.pop(item, None)
                return ""
            if name == "reconcile":
                item, quantity, guard = fields
                self.assertEqual(guard, self.watcher.trim_guard())
                inventory[int(item)] = int(quantity)
                return "True"
            return {"bridge-info": "True|build", "pid": "123",
                    "in-game": "True", "conversation": "False"}[name]

        self.game.request.side_effect = request
        with patch.object(game, "open_game", self.open_bridge):
            await watchers.poll()
            await watchers.poll()
            self.assertEqual(inventory, {})
            self.ctx.locations_info[100].player = 1
            await watchers.poll()
            self.assertEqual(inventory, {5: 1})

        await self.poll(deaths=1)
        self.game.request.side_effect = request
        with patch.object(game, "open_game", self.open_bridge):
            await watchers.poll()
            self.assertEqual(inventory, {})
        self.ctx.send_msgs.assert_not_awaited()

    async def test_munny_and_purchase_are_saved_at_bell_after_respawn(self):
        sync = game.MunnySync(0, 1, self.ctx.send_msgs, save_sync=True)
        self.ctx.munny = sync
        sync.receive("Retrieved", {"keys": {sync.key: 40}})

        await self.poll(munny=100)
        self.game.request.assert_any_await("restore-munny 100 0 40 123 2")
        await self.poll(munny=47)
        self.watcher.queue_check(8)
        await self.poll(munny=42)
        self.ctx.send_msgs.assert_not_awaited()

        await self.poll(munny=42, deaths=1, health=0)
        await self.poll(munny=100, deaths=1)
        self.game.request.assert_any_await("restore-munny 100 1 40 123 2")
        self.assertFalse(self.watcher.temporary_checks)
        self.ctx.send_msgs.assert_not_awaited()

        await self.poll(munny=47, deaths=1)
        self.watcher.queue_check(8)
        await self.poll(munny=42, saves=3)
        self.ctx.send_msgs.assert_any_await([{
            "cmd": "Set", "key": sync.key, "want_reply": True,
            "operations": [{"operation": "replace", "value": 42}],
        }])
        self.ctx.send_msgs.assert_awaited_with([{"cmd": "LocationChecks", "locations": [108]}])
        self.assertEqual(self.ctx.send_msgs.await_count, 2)

        await self.poll(munny=45, saves=3)
        self.assertEqual(self.ctx.send_msgs.await_count, 2)
        self.assertEqual(sync.sealed_balance, 42)

    async def test_latest_bell_balance_survives_reconnect_while_previous_write_is_pending(self):
        send = AsyncMock()
        sync = game.MunnySync(0, 1, send, save_sync=True)
        self.ctx.munny = sync
        sync.receive("Retrieved", {"keys": {sync.key: 40}})
        await self.poll()
        await self.poll(saves=3, munny=43)
        await self.poll(saves=4, munny=38)
        send.assert_awaited_once()
        self.assertEqual(sync.pending, 43)
        self.assertEqual(sync.sealed_balance, 38)

        sync.active = False
        sync.reconnect()
        sync.receive("Retrieved", {"keys": {sync.key: 43}})
        await self.poll(saves=4, munny=38)
        send.assert_awaited_with([{
            "cmd": "Set", "key": sync.key, "want_reply": True,
            "operations": [{"operation": "replace", "value": 38}],
        }])
        sync.receive("SetReply", {"key": sync.key, "value": 38})
        self.assertIsNone(sync.sealed_balance)
