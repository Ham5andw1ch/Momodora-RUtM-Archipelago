import asyncio
import re
from contextlib import asynccontextmanager
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import game
from bridge import BridgeError, GameplaySync


class LocalhostTests(unittest.IsolatedAsyncioTestCase):
    async def test_incompatible_bridge_receives_no_commands(self):
        for greeting in ("momodora-memory/1", f"{game.BRIDGE_PROTOCOL} 0.0.0"):
            with self.subTest(greeting=greeting):
                received = asyncio.get_running_loop().create_future()

                async def serve(reader, writer):
                    writer.write(f"ok\t{greeting}\n".encode("ascii"))
                    await writer.drain()
                    received.set_result(await reader.read())
                    writer.close()
                    await writer.wait_closed()

                listener = await asyncio.start_server(serve, game.HOST, 0)
                async with listener:
                    with patch.object(game, "PORT", listener.sockets[0].getsockname()[1]):
                        with self.assertRaisesRegex(game.BridgeError, "bridge version mismatch"):
                            async with game.open_game():
                                self.fail("An incompatible bridge opened a game session.")
                        self.assertEqual(await asyncio.wait_for(received, timeout=2), b"")

    async def test_linux_client_reconciles_mixed_items_and_recovers_after_loading(self):
        received = [8, 4, 4, 27, 34, 34, 43, 54, 54, 55]
        expected = {8: 1, 4: 2, 27: 1, 34: 2, 43: 1, 54: 2}
        inventory = {42: 1, 6: 1, 31: 1, 4: 5}
        equipped = {17}
        requests = []
        messages = []
        restored = []
        audits = []
        attachments = []
        traces = []
        pid = 103
        writable = False
        loaded = True
        repair_door = False

        async def serve(reader, writer):
            greeting = f"ok\t{game.BRIDGE_GREETING}\n".encode("ascii")
            writer.write(greeting)
            await writer.drain()
            try:
                hello = await reader.readline()
                if hello != f"hello {game.BRIDGE_GREETING}\n".encode("ascii"):
                    return
                writer.write(greeting)
                await writer.drain()
                while raw := await reader.readline():
                    command = raw.decode().strip()
                    if command == "bridge-info":
                        result = f"{writable}|test-build"
                    elif command == "pid":
                        result = str(pid)
                    elif command in ("in-game", "conversation"):
                        result = str(command == "in-game" and loaded)
                    elif command.startswith("trim-inventory "):
                        _, payload, managed = command.split()
                        managed = set(map(int, managed.split(",")))
                        desired = {} if payload == "-" else dict(
                            (int(part.split(":")[0]), int(part.split(":")[1])) for part in payload.split(",")
                        )
                        before = inventory.copy()
                        old_equipped = equipped.copy()
                        equipped.difference_update(managed - desired.keys())
                        for item in list(inventory):
                            if item not in managed:
                                continue
                            if item not in desired:
                                del inventory[item]
                            elif inventory[item] > desired[item]:
                                inventory[item] = desired[item]
                        result = "removed or reduced" if inventory != before or equipped != old_equipped else ""
                    elif command.startswith("observe "):
                        traces.append(command.split()[1])
                        result = f"room=21 saves=0 items={inventory}"
                    else:
                        _, item, quantity = command.split()
                        item, quantity = int(item), int(quantity)
                        requests.append((item, quantity))
                        result = str(item not in equipped and inventory.get(item) != quantity)
                        if repair_door and item == 27 and result == "False":
                            result = "FlagOnly"
                        if item not in equipped:
                            inventory[item] = quantity
                    writer.write(f"ok\t{result}\n".encode())
                    await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        listener = await asyncio.start_server(serve, game.HOST, 0)
        async with listener:
            with patch.object(game, "PORT", listener.sockets[0].getsockname()[1]):
                watcher = game.GameWatcher(lambda: received, messages.append, lambda: True, audit=audits.append,
                                           managed_items=lambda: game.managed_item_ids({}, {39, 56}),
                                           on_restore=restored.append, on_attach=lambda: attachments.append(pid))
                await watcher.poll()
                self.assertEqual(requests, [])
                self.assertEqual(attachments, [103])
                self.assertTrue(watcher.bridge_connected)
                self.assertFalse(watcher.bridge_writable)
                self.assertEqual(watcher.bridge_build, "test-build")
                self.assertEqual(watcher.inventory_state, "Read-only")
                writable = True
                await watcher.poll()
                self.assertEqual(inventory, {42: 1, 6: 1, **expected})
                self.assertNotIn(31, inventory)
                self.assertFalse(equipped)
                self.assertEqual(dict(requests), expected)
                self.assertTrue(any("trim result=" in line for line in audits))
                self.assertEqual(restored, [["8", "27", "34", "43", "54"]])
                self.assertEqual(watcher.inventory_state, "Restoring inventory")
                self.assertEqual(traces[-1], traces[-2])
                self.assertTrue(any(f"trace={traces[-1]} after reconciliation" in line for line in audits))
                self.assertTrue(any("reconcile item=8 quantity=1 result=wrote" in line for line in audits))
                count = len(messages)
                await watcher.poll()
                self.assertEqual(len(messages), count)
                self.assertEqual(watcher.inventory_state, "In sync")
                repair_door = True
                await watcher.poll()
                repair_door = False
                self.assertEqual(len(messages), count)
                self.assertEqual(len(restored), 1)
                self.assertTrue(any("item=27 result=door-flag-repaired" in line for line in audits))
                del inventory[8]  # Equipping moves it out of the scanned list.
                equipped.add(8)
                await watcher.poll()
                self.assertNotIn(8, inventory)
                received.append(11)
                watcher.note_deliveries([11])
                await watcher.poll()
                self.assertIn(11, inventory)
                self.assertEqual(len(restored), 1)
                expected[11] = 1
                inventory.clear()
                equipped.clear()
                loaded = False
                await watcher.poll()
                self.assertFalse(watcher.loaded_on_previous_poll)
                self.assertEqual(watcher.inventory_state, "Waiting for a save")
                received.append(13)
                watcher.note_deliveries([13])
                expected[13] = 1
                loaded = True
                await watcher.poll()
                self.assertEqual(inventory, {})
                self.assertEqual(watcher.inventory_state, "Waiting for save to settle")
                await watcher.poll()
                self.assertEqual(inventory, expected)
                self.assertEqual(watcher.inventory_state, "Restoring inventory")
                self.assertEqual(set(restored[-1]), {str(item) for item in expected})

                pid = 104
                inventory.clear()
                await watcher.poll()
                self.assertEqual(inventory, {})
                await watcher.poll()
                self.assertEqual(inventory, expected)
                self.assertIn("Attached to Momodora 1.07 (PID 104).", messages)
                self.assertEqual(attachments, [103, 104])
                received.clear()
                await watcher.poll()
                self.assertEqual(inventory, {})

    def test_managed_pool_respects_room_options(self):
        ordinary = game.managed_item_ids({}, set())
        hard = game.managed_item_ids({"hard_mode": True}, {39, 56})
        self.assertTrue({6, 34, 54}.isdisjoint(ordinary))
        self.assertTrue({6, 34, 54} <= hard)
        self.assertTrue({1, 16, 22, 32, 42, 45}.isdisjoint(hard))

    def test_bridge_covers_every_apworld_inventory_id(self):
        root = Path(__file__).resolve().parent
        archive = root / "out" / "momo4.apworld"
        if not archive.exists():
            self.skipTest("Build python-client/out/momo4.apworld to check inventory coverage.")
        with ZipFile(archive) as package:
            upstream = package.read("momo4/Items.py").decode()
        ap_items = {int(item) for item in re.findall(r": ItemData\((\d+)", upstream)}
        bridge = (root.parent / "memory-helper" / "GameMemory.cs").read_text()
        initializer = bridge.split("ItemIds = new HashSet<int> {")[1].split("};")[0]
        bridge_items = {int(item) for item in re.findall(r"\d+", initializer)}
        self.assertEqual(bridge_items, ap_items - {game.FINAL_BOSS_CLEAR})


class MunnySyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_restore_updates_and_rollback(self):
        from unittest.mock import AsyncMock

        send = AsyncMock()
        sync = game.MunnySync(1, 2, send)
        bridge = AsyncMock()
        await sync.poll(bridge)
        bridge.request.assert_not_awaited()

        sync.receive("Retrieved", {"keys": {sync.key: 75}})
        bridge.request.side_effect = ["10|0", "False", "15|0", "True", "80|0"]
        await sync.poll(bridge)
        self.assertIsNone(sync.deaths)
        await sync.poll(bridge)
        bridge.request.assert_awaited_with("restore-munny 15 0 75")
        await sync.poll(bridge)
        send.assert_awaited_once_with([{"cmd": "Set", "key": "momo4_munny_1_2", "want_reply": True,
                                       "operations": [{"operation": "replace", "value": 80}]}])

        bridge.request.side_effect = ["75|1", "75|1", "True", "60|1", "", "75|1", "True"]
        await sync.poll(bridge)
        send.assert_awaited_once()
        sync.receive("SetReply", {"key": sync.key, "value": 80})
        await sync.poll(bridge)
        bridge.request.assert_awaited_with("restore-munny 75 1 80")

        await sync.poll(bridge)
        sync.receive("SetReply", {"key": sync.key, "value": 60})
        await sync.poll(bridge)
        await sync.poll(bridge)
        bridge.request.assert_awaited_with("restore-munny 75 1 60")

    async def test_missing_key_restores_zero_before_publishing_pickups(self):
        from unittest.mock import AsyncMock

        send = AsyncMock()
        sync = game.MunnySync(0, 1, send)
        bridge = AsyncMock()
        bridge.request.side_effect = ["125|0", "True", "5|0", "5|0", "5|0"]
        sync.receive("Retrieved", {"keys": {sync.key: None}})
        await sync.poll(bridge)
        bridge.request.assert_awaited_with("restore-munny 125 0 0")
        send.assert_not_awaited()

        await sync.poll(bridge)
        with patch.object(game.time, "monotonic", return_value=sync.retry_at):
            await sync.poll(bridge)
        self.assertEqual(send.await_count, 2)
        self.assertEqual(send.await_args_list[0], send.await_args_list[1])
        self.assertEqual(send.await_args.args[0][0]["operations"],
                         [{"operation": "replace", "value": 5}])

        sync.receive("SetReply", {"key": sync.key, "value": 5})
        await sync.poll(bridge)
        self.assertEqual(sync.balance, 5)
        self.assertEqual(send.await_count, 2)


class GameplaySyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_pause_drains_the_active_bridge_session(self):
        events = []

        @asynccontextmanager
        async def connect():
            events.append("opened")
            try:
                yield object()
            finally:
                events.append("closed")

        async def cleanup(open_bridge):
            async with open_bridge():
                events.append("cleanup")

        sync = GameplaySync(connect)
        async with sync.open_game():
            pause = asyncio.create_task(sync.set_enabled(False, cleanup))
            await asyncio.sleep(0)
            self.assertEqual(events, ["opened"])
        await pause
        self.assertEqual(events, ["opened", "closed", "opened", "cleanup", "closed"])

        with self.assertRaisesRegex(BridgeError, "Gameplay sync is off"):
            async with sync.open_game():
                self.fail("A paused session reached the bridge")
        self.assertEqual(events[-1], "closed")
        self.assertEqual(events.count("opened"), 2)

        await sync.set_enabled(True, cleanup)
        async with sync.open_game():
            self.assertEqual(events[-1], "opened")

    async def test_failed_cleanup_leaves_bridge_gate_closed(self):
        async def cleanup(_):
            raise BridgeError("Close the shop")

        sync = GameplaySync()
        with self.assertRaisesRegex(BridgeError, "Close the shop"):
            await sync.set_enabled(False, cleanup)
        with self.assertRaisesRegex(BridgeError, "Gameplay sync is off"):
            async with sync.open_game():
                self.fail("A failed cleanup reopened the bridge")
