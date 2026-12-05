"""Momodora Archipelago text client and manual crest recovery."""
import argparse
import asyncio
import getpass
import json
from pathlib import Path
import sys
import threading
from urllib.parse import urlsplit
import uuid

GAME = "Momodora 4 - Reverie Under the Moonlight"
CRESTS = {
    50: "Crest Fragment - Bow Power",
    51: "Crest Fragment - Bow Speed",
    52: "Crest Fragment - Dash",
    53: "Crest Fragment - Warp",
}


def open_game(writable=False):
    if sys.platform != "win32":
        raise RuntimeError("Run the game bridge from Windows Python in the same environment as Momodora.")
    import clr

    dll = Path(__file__).resolve().parent.parent / "memory-helper" / "Momodora.Memory.dll"
    if not dll.is_file():
        raise RuntimeError(f"Build the memory helper first. Expected {dll}.")
    clr.AddReference(str(dll))
    from Momodora.Memory import GameMemory

    return GameMemory.Attach(writable)


def game_status():
    game = open_game()
    try:
        if not game.InGame:
            return "Attached to 1.07. Load a save to inspect inventory."
        items = ", ".join(CRESTS.get(i, str(i)) for i in game.ReadInventory())
        return f"Room {game.Room} | saves {game.SaveCount} | deaths {game.DeathCount} | inventory {items or 'empty'}"
    finally:
        game.Dispose()


class Room:
    def __init__(self, args):
        self.args = args
        self.items = []
        self.names = {}
        self.players = {0: "Archipelago"}
        self.base_offset = None
        self.team = None

    async def send(self, socket, command, **fields):
        await socket.send(json.dumps([{"cmd": command, **fields}]))

    async def receive(self, socket):
        async for message in socket:
            for packet in json.loads(message):
                await self.handle(socket, packet)

    async def handle(self, socket, packet):
        kind = packet["cmd"]
        if kind == "RoomInfo":
            await self.send(socket, "Connect", game=GAME, name=self.args.slot,
                            password=self.args.password, uuid=str(uuid.uuid4()),
                            version={"major": 0, "minor": 6, "build": 0, "class": "Version"},
                            tags=[], items_handling=7, slot_data=True)
        elif kind == "ConnectionRefused":
            raise RuntimeError("Room refused connection. " + ", ".join(packet["errors"]))
        elif kind == "Connected":
            self.base_offset = int(packet["slot_data"]["base_offset"])
            self.team = packet["team"]
            self.update_players(packet)
            print("Connected. /help lists commands.")
            await self.send(socket, "GetDataPackage", games=[GAME])
        elif kind == "RoomUpdate":
            self.update_players(packet)
        elif kind == "DataPackage":
            ids = packet["data"]["games"].get(GAME, {}).get("item_name_to_id", {})
            self.names.update((item_id, name) for name, item_id in ids.items())
        elif kind == "ReceivedItems":
            index = packet["index"]
            incoming = [(item["item"], item["location"], item["player"], item.get("flags", 0))
                        for item in packet["items"]]
            if index == 0:
                self.items = list(incoming)
            elif index <= len(self.items):
                self.items.extend(incoming[len(self.items) - index:])
            else:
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
        for player in packet.get("players", []):
            if player["team"] == self.team:
                self.players[player["slot"]] = player["alias"]

    async def commands(self, socket, lines):
        while (line := await lines.get()) is not None:
            command, _, argument = line.partition(" ")
            try:
                if command == "/quit":
                    return
                if command == "/help":
                    print("/received, /game, /restore-dash, /quit. Plain text sends chat.")
                elif command == "/received":
                    if not self.items:
                        print("No items received yet.")
                    for index, (item, location, sender, _) in enumerate(self.items, 1):
                        local_id = item - self.base_offset if self.base_offset is not None else None
                        name = self.names.get(item, CRESTS.get(local_id, str(item)))
                        print(f"{index}. {name} from {self.players.get(sender, sender)} (location {location})")
                elif command == "/game":
                    print(game_status())
                elif command == "/restore-dash":
                    self.restore_dash()
                elif command.startswith("/"):
                    print("Unknown command. Try /help.")
                elif line and self.base_offset is not None:
                    await self.send(socket, "Say", text=line)
            except Exception as error:
                print(f"{command} failed: {error}", file=sys.stderr)

    def restore_dash(self):
        if not self.args.allow_restore:
            raise RuntimeError("Start with --allow-restore to enable game writes.")
        if self.base_offset is None or not any(item[0] == self.base_offset + 52 for item in self.items):
            raise RuntimeError("The room hasn't confirmed Dash for this slot.")
        game = open_game(writable=True)
        try:
            if game.RestoreCrestFragment(52):
                print("Restored Dash in the active game. Verify it and save at a bell.")
            else:
                print("Dash is already present in the active inventory.")
        finally:
            game.Dispose()


async def play(args):
    from websockets.asyncio.client import connect

    address = args.address if "://" in args.address else f"wss://{args.address}"
    if urlsplit(address).scheme not in ("ws", "wss"):
        raise ValueError("Use a ws:// or wss:// room address.")

    loop = asyncio.get_running_loop()
    lines = asyncio.Queue()

    def read_console():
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address", nargs="?", help="Room address. Use ws:// for plaintext rooms.")
    parser.add_argument("slot", nargs="?")
    parser.add_argument("--password", action="store_true", help="Prompt for the room password.")
    parser.add_argument("--game-status", action="store_true", help="Inspect 1.07 locally without a room.")
    parser.add_argument("--allow-restore", action="store_true", help="Enable the manual /restore-dash command.")
    args = parser.parse_args()

    if not args.game_status and not (args.address and args.slot):
        parser.error("provide both a room address and slot, or use --game-status")
    try:
        if args.game_status:
            print(game_status())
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
