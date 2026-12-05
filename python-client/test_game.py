import asyncio
import re
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import game


class LocalhostTests(unittest.IsolatedAsyncioTestCase):
    async def test_linux_client_reconciles_mixed_items_and_recovers_after_loading(self):
        received = [8, 4, 4, 27, 34, 34, 43, 54, 54, 55]
        expected = {8: 1, 4: 2, 27: 1, 34: 2, 43: 1, 54: 2}
        inventory = {}
        requests = []
        messages = []
        audits = []
        traces = []
        pid = 103
        writable = False
        loaded = True

        async def serve(reader, writer):
            writer.write(b"ok\tmomodora-memory/1\n")
            await writer.drain()
            try:
                while raw := await reader.readline():
                    command = raw.decode().strip()
                    if command == "pid":
                        result = str(pid)
                    elif command in ("in-game", "conversation"):
                        result = str(command == "in-game" and loaded)
                    elif command == "deaths":
                        result = "0"
                    elif command.startswith("observe "):
                        traces.append(command.split()[1])
                        result = f"room=21 saves=0 items={inventory}"
                    else:
                        _, item, quantity = command.split()
                        item, quantity = int(item), int(quantity)
                        requests.append((item, quantity))
                        result = str(inventory.get(item) != quantity)
                        inventory[item] = quantity
                    writer.write(f"ok\t{result}\n".encode())
                    await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        listener = await asyncio.start_server(serve, game.HOST, 0)
        async with listener:
            with patch.object(game, "PORT", listener.sockets[0].getsockname()[1]):
                watcher = game.GameWatcher(lambda: received, messages.append, lambda: writable, audit=audits.append)
                await watcher.poll()
                self.assertEqual(requests, [])
                writable = True
                await watcher.poll()
                self.assertEqual(inventory, expected)
                self.assertEqual(dict(requests), expected)
                self.assertEqual(traces[-1], traces[-2])
                self.assertTrue(any(f"trace={traces[-1]} after reconciliation" in line for line in audits))
                self.assertTrue(any("reconcile item=4 quantity=2 result=wrote" in line for line in audits))
                count = len(messages)
                await watcher.poll()
                self.assertEqual(len(messages), count)
                del inventory[8]  # An equipped passive can leave the scanned list.
                await watcher.poll()
                self.assertNotIn(8, inventory)
                inventory.clear()
                loaded = False
                await watcher.poll()
                loaded = True
                await watcher.poll()
                self.assertEqual(inventory, {})
                await watcher.poll()
                self.assertEqual(inventory, expected)

                pid = 104
                inventory.clear()
                await watcher.poll()
                self.assertEqual(inventory, {})
                await watcher.poll()
                self.assertEqual(inventory, expected)
                self.assertIn("Attached to Momodora 1.07 (PID 104).", messages)

    def test_bridge_covers_every_apworld_inventory_id(self):
        root = Path(__file__).resolve().parent
        archive = root / "momo4.apworld"
        if not archive.exists():
            self.skipTest("Build momo4.apworld to check inventory coverage.")
        with ZipFile(archive) as package:
            upstream = package.read("momo4/Items.py").decode()
        ap_items = {int(item) for item in re.findall(r": ItemData\((\d+)", upstream)}
        bridge = (root.parent / "memory-helper" / "GameMemory.cs").read_text()
        initializer = bridge.split("ItemIds = new HashSet<int> {")[1].split("};")[0]
        bridge_items = {int(item) for item in re.findall(r"\d+", initializer)}
        self.assertEqual(bridge_items, ap_items - {game.FINAL_BOSS_CLEAR})
