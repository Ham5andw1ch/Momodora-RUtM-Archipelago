"""Drive checks from a disposable Momodora Archipelago slot."""
import argparse
import asyncio
import getpass
import json
import sys
from urllib.parse import urlsplit
from uuid import uuid4

from constants import GAME

EQUIPMENT = ("Bellflower - Sacred Ordalia Grove", "Astral Charm", "Bellflower - Karst City")
COUNTERS = ("Magnet Stone", "Shop - Crystal Seed", "Shop - Faerie Tear", "Shop - Ring of Candor")
GROUPS = {"@equipment": EQUIPMENT, "@counters": COUNTERS, "@all": EQUIPMENT + COUNTERS}


class TestSlot:
    def __init__(self, socket):
        """Keep one packet iterator so status, scouts, and checks share the same history."""
        self.socket = socket
        self.packets = self.read_packets()
        self.received = []

    async def read_packets(self):
        """Collect item replay while yielding packets to the command waiting for them."""
        async for message in self.socket:
            for packet in json.loads(message):
                if packet["cmd"] == "ReceivedItems":
                    index = packet["index"]
                    if index == 0:
                        self.received = list(packet["items"])
                    elif index == len(self.received):
                        self.received.extend(packet["items"])
                yield packet

    async def send(self, command, **fields):
        """Send a single request in Archipelago's packet-list envelope."""
        await self.socket.send(json.dumps([{"cmd": command, **fields}]))

    async def wait_for(self, command, predicate=lambda packet: True):
        """Wait for the relevant reply while surfacing protocol errors and timeouts."""
        async with asyncio.timeout(10):
            async for packet in self.packets:
                if packet["cmd"] == "ConnectionRefused":
                    raise RuntimeError(", ".join(packet["errors"]))
                if packet["cmd"] == "InvalidPacket":
                    raise RuntimeError(packet.get("text") or repr(packet))
                if packet["cmd"] == command and predicate(packet):
                    return packet
        raise RuntimeError(f"Server disconnected while waiting for {command}.")

    async def join(self, slot, password, *, observer=False):
        """Authenticate the fixture slot and load IDs and names used in the output."""
        info = await self.wait_for("RoomInfo")
        await self.send("Connect", game=GAME, name=slot, password=password,
                        version=info["version"], uuid=str(uuid4()),
                        items_handling=7 if observer else 0, tags=["Tracker"] if observer else [],
                        slot_data=False)
        connected = await self.wait_for("Connected")
        self.checked = set(connected["checked_locations"])
        self.missing = set(connected["missing_locations"])
        self.players = {
            entry["slot"]: entry["name"] for entry in connected.get("players", [])
            if entry["team"] == connected["team"]
        }
        await self.send("GetDataPackage", games=[GAME])
        package = (await self.wait_for("DataPackage"))["data"]["games"][GAME]
        self.locations = {location: name for name, location in package["location_name_to_id"].items()}
        self.items = {item: name for name, item in package["item_name_to_id"].items()}

    def status(self):
        """Display the play slot's confirmed checks and received items by name."""
        return {
            "checked_locations": [self.describe(location) for location in sorted(self.checked)],
            "missing_locations": len(self.missing),
            "received_items": [
                {"item": self.items.get(entry["item"], entry["item"]),
                 "source": self.locations.get(entry["location"], entry["location"]),
                 "sender": self.players.get(entry["player"], entry["player"])}
                for entry in self.received
            ],
        }

    def describe(self, location):
        """Show one fixture location with its observed checked state."""
        return {"id": location, "location": self.locations.get(location, str(location)),
                "checked": location in self.checked}

    def resolve(self, selector):
        """Resolve a fixture selector to a location enabled for this slot."""
        locations = self.checked | self.missing
        if selector.isdecimal() and int(selector) in locations:
            return int(selector)
        for location in locations:
            if self.locations.get(location, "").casefold() == selector.casefold():
                return location
        raise ValueError(f"No location in this slot matches {selector!r}. Run list to see valid locations.")

    async def scout(self, locations):
        """Read placements without creating hints so scenario validation leaves the room alone."""
        await self.send("LocationScouts", locations=locations, create_as_hint=0)
        packet = await self.wait_for("LocationInfo")
        contents = {entry["location"]: entry for entry in packet["locations"]}
        return [
            {**self.describe(location),
             "item": self.items.get(contents[location]["item"], contents[location]["item"]),
             "recipient": self.players.get(contents[location]["player"], contents[location]["player"])}
            for location in locations
        ]

    async def check(self, locations):
        """Send missing checks and wait for the server to confirm them before returning."""
        pending = set(locations) - self.checked
        if pending:
            await self.send("LocationChecks", locations=sorted(pending))
            while pending:
                update = await self.wait_for("RoomUpdate", lambda packet: "checked_locations" in packet)
                checked = set(update["checked_locations"])
                self.checked.update(checked)
                self.missing.difference_update(checked)
                pending.difference_update(checked)
        return [self.describe(location) for location in locations]


async def run(args, password):
    """Use observer mode for status and the harness slot for scenario operations."""
    from websockets.asyncio.client import connect

    address = args.address if "://" in args.address else f"ws://{args.address}"
    if urlsplit(address).scheme not in ("ws", "wss"):
        raise ValueError("Use a ws:// or wss:// Archipelago room address.")
    async with connect(address, max_size=32 * 1024 * 1024) as socket:
        slot = TestSlot(socket)
        if args.command == "status":
            await slot.join(args.slot or "MomodoraTest", password, observer=True)
            return slot.status()

        await slot.join(args.slot or "TestHarness", password)
        if args.command == "prepare":
            names = EQUIPMENT if args.scenario == "fresh" else COUNTERS
            locations = [slot.resolve(name) for name in names]
            placements = await slot.scout(locations)
            expected = ("Crest Fragment - Dash", "Red Ring", "Monastery Key") if args.scenario == "fresh" else (
                "Bellflower", "Bellflower", "Ivory Bug", "Vitality Fragment")
            if [(entry["item"], entry["recipient"]) for entry in placements] != [(item, "MomodoraTest") for item in expected]:
                raise RuntimeError("Room fixture does not match this scenario. No checks were sent.")
            await slot.check(locations)
            return [{**entry, "checked": True} for entry in placements]

        if args.command == "list":
            locations = slot.missing if args.missing else slot.missing | slot.checked
            return [slot.describe(location) for location in sorted(locations)]
        selectors = (name for selector in args.locations for name in GROUPS.get(selector, (selector,)))
        locations = list(dict.fromkeys(slot.resolve(selector) for selector in selectors))
        if args.command == "scout":
            return await slot.scout(locations)
        return await slot.check(locations)


def main():
    """Parse fixture commands and report their results as JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--address", default="ws://127.0.0.1:38281")
    parser.add_argument("--slot", help="Defaults to TestHarness for checks or MomodoraTest for status.")
    parser.add_argument("--password", action="store_true", help="Prompt for the room password.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="Read the play slot's received history and server-confirmed checks.")
    commands.add_parser("prepare", help="Pre-check a verified scenario.").add_argument("scenario", choices=("fresh", "existing"))
    commands.add_parser("list", help="List locations and checked state.").add_argument("--missing", action="store_true")
    scout = commands.add_parser("scout", help="Show what a location sends and to whom.")
    check = commands.add_parser("check", help="Send checks and wait for server confirmation.")
    for command in (scout, check):
        command.add_argument("locations", nargs="+", help="Location IDs, exact names, or a fixture group (@equipment, @counters, @all).")
    args = parser.parse_args()
    try:
        password = getpass.getpass("Room password: ") if args.password else None
        print(json.dumps(asyncio.run(run(args, password)), indent=2))
    except (RuntimeError, ValueError, KeyError, OSError) as error:
        print(f"Test slot: {error or 'Timed out waiting for the server.'}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
