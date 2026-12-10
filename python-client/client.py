"""Optional terminal entry point for room chat, received-item inspection, and inventory sync through the Memory Bridge. Full gameplay checks and Save Sync run through the Launcher client."""
import argparse
import asyncio
import getpass
import json
import sys
import threading
from urllib.parse import urlsplit
import uuid

from bridge import open_game
from constants import GAME
from diagnostics import game_status
from inventory import GameWatcher
from item_policy import managed_item_ids
from munny import MunnySync
class Room:
    def __init__(self, args):
        """Keep independent room state for one terminal connection."""
        self.args = args
        self.items = []
        self.names = {}
        self.players = {0: "Archipelago"}
        self.base_offset = None
        self.team = None
        self.munny = None
        self.history_ready = False
        self.history_probe = None
        self.world_settings = {}
        self.locations = set()
        self.verbose = False

    def report(self, message):
        """Show watcher chatter only when the operator enables verbose mode."""
        if self.verbose:
            print(message)

    async def send(self, socket, command, **fields):
        """Send a single command in the server's packet-list envelope."""
        await socket.send(json.dumps([{"cmd": command, **fields}]))

    async def receive(self, socket):
        """Consume socket messages separately from terminal input."""
        async for message in socket:
            for packet in json.loads(message):
                await self.handle(socket, packet)

    async def handle(self, socket, packet):
        """Translate room packets into the limited state needed by this terminal session."""
        kind = packet["cmd"]
        if self.munny:
            self.munny.receive(kind, packet)
        if kind == "RoomInfo":
            await self.send(socket, "Connect", game=GAME, name=self.args.slot,
                            password=self.args.password, uuid=str(uuid.uuid4()),
                            version={"major": 0, "minor": 6, "build": 0, "class": "Version"},
                            tags=[], items_handling=7, slot_data=True)
        elif kind == "ConnectionRefused":
            raise RuntimeError("Room refused connection. " + ", ".join(packet["errors"]))
        elif kind == "Connected":
            self.world_settings = packet["slot_data"]
            self.base_offset = int(self.world_settings["base_offset"])
            self.locations = {location - self.base_offset for location in
                              packet["checked_locations"] + packet["missing_locations"]}
            self.team = packet["team"]
            self.update_players(packet)
            print("Connected. /help lists commands.")
            if self.world_settings.get("save_sync"):
                print("Use Momodora RUtM Client in the Archipelago Launcher to play with Save Sync.")
            self.history_probe = "momo4_history_" + uuid.uuid4().hex
            if self.munny:
                self.munny.active = False

            async def send_munny(messages):
                """Send the synchronizer's packet list through the current room socket."""
                await socket.send(json.dumps(messages))

            self.munny = MunnySync(self.team, packet["slot"], send_munny)
            await self.send(socket, "Get", keys=[self.history_probe, self.munny.key])
            await self.send(socket, "GetDataPackage", games=[GAME])
        elif kind == "RoomUpdate":
            self.update_players(packet)
        elif kind == "DataPackage":
            ids = packet["data"]["games"].get(GAME, {}).get("item_name_to_id", {})
            self.names.update((item_id, name) for name, item_id in ids.items())
        elif kind == "Retrieved" and self.history_probe in packet.get("keys", {}):
            if not self.items:
                self.history_ready = True
            self.history_probe = None
        elif kind == "ReceivedItems":
            index = packet["index"]
            incoming = [(item["item"], item["location"], item["player"], item.get("flags", 0))
                        for item in packet["items"]]
            if index == 0:
                self.items = list(incoming)
                self.history_ready = True
            elif self.history_ready and index <= len(self.items):
                self.items.extend(incoming[len(self.items) - index:])
            else:
                self.history_ready = False
                self.history_probe = None
                await self.send(socket, "Sync")
        elif kind == "PrintJSON":
            parts = []
            for part in packet["data"]:
                value = part["text"]
                if value.isdecimal() and part.get("type") in ("player_id", "item_id"):
                    lookup = self.players if part["type"] == "player_id" else self.names
                    value = lookup.get(int(value), value)
                parts.append(value)
            print("".join(parts))

    def update_players(self, packet):
        """Keep aliases for players on the authenticated slot's team."""
        for player in packet.get("players", []):
            if player["team"] == self.team:
                self.players[player["slot"]] = player["alias"]

    async def commands(self, socket, lines):
        """Dispatch diagnostics and chat without blocking the socket receive task."""
        while (line := await lines.get()) is not None:
            command, _, argument = line.partition(" ")
            try:
                if command == "/quit":
                    return
                if command == "/help":
                    print("/received, /game, /verbose [on|off], /quit. Plain text sends chat.")
                elif command == "/verbose":
                    if argument in ("on", "off"):
                        self.verbose = argument == "on"
                    elif argument:
                        print("Usage: /verbose on or /verbose off")
                        continue
                    print(f"Verbose logging is {'on' if self.verbose else 'off'}.")
                elif command == "/received":
                    if not self.items:
                        print("No items received yet.")
                    for index, (item, location, sender, _) in enumerate(self.items, 1):
                        name = self.names.get(item, str(item))
                        print(f"{index}. {name} from {self.players.get(sender, sender)} (location {location})")
                elif command == "/game":
                    print(await game_status(self.item_name))
                elif command.startswith("/"):
                    print("Unknown command. Try /help.")
                elif line and self.base_offset is not None:
                    await self.send(socket, "Say", text=line)
            except Exception as error:
                print(f"{command} failed: {error}", file=sys.stderr)

    def earned_items(self):
        """Expose the slot's delivered local item IDs once the initial history is complete."""
        if self.base_offset is not None and self.history_ready:
            return [item[0] - self.base_offset for item in self.items]
        return None

    def item_name(self, item):
        """Translate a local game item ID into a catalog name for console output."""
        if self.base_offset is not None:
            return self.names.get(item + self.base_offset, f"item {item}")
        return f"item {item}"


async def play(args):
    """Run server reads, terminal input, and inventory polling for one session."""
    from websockets.asyncio.client import connect

    address = args.address if "://" in args.address else f"wss://{args.address}"
    if urlsplit(address).scheme not in ("ws", "wss"):
        raise ValueError("Use a ws:// or wss:// room address.")

    loop = asyncio.get_running_loop()
    lines = asyncio.Queue()

    def read_console():
        """Move blocking stdin reads off the event loop and signal EOF to the dispatcher."""
        try:
            for line in sys.stdin:
                loop.call_soon_threadsafe(lines.put_nowait, line.strip())
        except RuntimeError:
            return
        if not loop.is_closed():
            loop.call_soon_threadsafe(lines.put_nowait, None)

    async with connect(address, max_size=32 * 1024 * 1024) as socket:
        thread = threading.Thread(target=read_console, daemon=True)
        thread.start()
        room = Room(args)
        tasks = [asyncio.create_task(room.receive(socket)), asyncio.create_task(room.commands(socket, lines))]
        watcher = GameWatcher(room.earned_items, room.report,
                              lambda: args.sync_inventory and not room.world_settings.get("save_sync"),
                              room.item_name,
                              managed_items=lambda: managed_item_ids(room.world_settings, room.locations),
                              munny_sync=lambda: room.munny)
        tasks.append(asyncio.create_task(watcher.run()))
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def main():
    """Parse the terminal arguments and dispatch local inspection or a room connection."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address", nargs="?", help="Room address. Use ws:// for plaintext rooms.")
    parser.add_argument("slot", nargs="?")
    parser.add_argument("--password", action="store_true", help="Prompt for the room password.")
    parser.add_argument("--game-status", action="store_true", help="Inspect 1.07 locally without a room.")
    parser.add_argument("--sync-inventory", action="store_true", help="Automatically restore missing earned items.")
    args = parser.parse_args()

    if not args.game_status and not (args.address and args.slot):
        parser.error("provide both a room address and slot, or use --game-status")
    try:
        if args.game_status:
            print(asyncio.run(game_status()))
        else:
            args.password = getpass.getpass("Room password: ") if args.password else None
            asyncio.run(play(args))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
