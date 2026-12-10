"""The Item Tracker serves browser assets and slot snapshots on loopback. Reachability uses the packaged APWorld rules. Browser rendering and map geometry live in tracker_web."""
import asyncio
import json
import re
import pkgutil
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import SimpleNamespace

from BaseClasses import CollectionState, MultiWorld
from Utils import user_path

from . import Momo4World
from .Items import BASE_OFFSET
from .constants import FINAL_BOSS_CLEAR
from .Locations import locations_by_region
from .Settings import Goal, HardMode, IvoryBugs, VitalityFragments

PLAYER = 1
PARK = "Whiteleaf Memorial Park"
GARDEN_SKIP = "Garden Key skip (Bakman Patch)"
PALETTE_KEYS = {"collected", "in", "out", "trick", "unknown"}
ASSETS = {
    "/": ("index.html", "text/html"),
    "/map.css": ("map.css", "text/css"),
    "/map.js": ("map.js", "text/javascript"),
    "/map-topology.js": ("map-topology.js", "text/javascript"),
    "/area-colors.json": ("area-colors.json", "application/json"),
    "/rooms.json": ("rooms.json", "application/json"),
    "/map-pieces.json": ("map-pieces.json", "application/json"),
}


class Reachability:
    """Rebuild the APWorld graph for this slot and evaluate its current inventory."""

    def __init__(self, settings, location_ids):
        """Build a single-slot graph using the APWorld rules and server locations."""
        def has_category(field):
            """Infer enabled options from the server's locations when rebuilding the graph."""
            return any(getattr(location, field) and location.code + BASE_OFFSET in location_ids
                       for locations in locations_by_region.values() for location in locations.values())

        options = SimpleNamespace(
            goal=Goal(settings.get("goal", 0)),
            hard_mode=HardMode(settings.get("hard_mode", 0)),
            bugs=IvoryBugs(int(has_category("ivory_bug"))),
            vitality=VitalityFragments(int(has_category("vitality_fragment"))),
        )
        self.multiworld = MultiWorld(1)
        self.world = Momo4World(self.multiworld, PLAYER)
        self.multiworld.worlds[PLAYER] = self.world
        self.world.options = options
        self.world.create_regions()
        self.world.set_rules()
        self.regions = [
            region.name
            for region in self.multiworld.get_regions(PLAYER) if region.name != "Menu"
        ]
        self.locations = {
            location.address: location for location in self.multiworld.get_locations(PLAYER)
            if location.address in location_ids
        }
        self.item_names = {code: name for name, code in self.world.item_name_to_id.items()}
        self.park_entrance = self.multiworld.get_entrance(PARK, PLAYER)

    def evaluate(self, received):
        """Rebuild collection state from delivered items and compare reachability with the optional Garden skip."""
        inventory = Counter(entry.item for entry in received)

        def reachable():
            """Evaluate location rules with the observed quantities and no event sweep."""
            state = CollectionState(self.multiworld)
            for code, count in inventory.items():
                name = self.item_names.get(code)
                if name:
                    for _ in range(count):
                        state.collect(self.world.create_item(name), prevent_sweep=True)
            return {code for code, location in self.locations.items() if location.can_reach(state)}

        in_logic = reachable()
        garden_key = self.world.item_name_to_id["Garden Key"]
        bakman_patch = self.world.item_name_to_id["Bakman Patch"]
        if inventory[garden_key] or not inventory[bakman_patch]:
            return in_logic, set()

        # Re-evaluate only the park entrance. All downstream check requirements still apply.
        original_rule = self.park_entrance.access_rule
        try:
            self.park_entrance.access_rule = lambda state: state.has("Garden Key", PLAYER)
            without_skip = reachable()
            self.park_entrance.access_rule = lambda state: state.has("Bakman Patch", PLAYER)
            with_skip = reachable()
        finally:
            self.park_entrance.access_rule = original_rule
        return in_logic, with_skip - without_skip


class ProgressMap:
    def __init__(self, context):
        """Bind the local tracker lifetime and snapshot data to the Launcher context."""
        self.context = context
        self.runner = None
        self.url = None
        self.graph_key = None
        self.graph = None
        self.start_lock = asyncio.Lock()

    async def start(self):
        """Bind an HTTP server on loopback for the tracker assets and JSON endpoints."""
        from aiohttp import web

        async with self.start_lock:
            if self.runner is None:
                app = web.Application(client_max_size=128 * 1024)
                app.router.add_put("/palette.json", self.set_palette)
                app.router.add_get("/{path:.*}", self.respond)
                runner = web.AppRunner(app, access_log=None)
                await runner.setup()
                try:
                    await web.TCPSite(runner, "127.0.0.1", 0).start()
                    port = runner.addresses[0][1]
                except BaseException:
                    await runner.cleanup()
                    raise
                self.url = f"http://127.0.0.1:{port}"
                self.runner = runner
        return self.url

    async def close(self):
        """Release the HTTP runner when the Launcher session shuts down."""
        async with self.start_lock:
            if self.runner is not None:
                await self.runner.cleanup()

    def snapshot(self):
        """Project the authenticated slot into JSON, evaluating logic only after item history is ready."""
        ctx = self.context
        if not ctx.server or ctx.slot is None or ctx.base_offset is None:
            self.graph_key = self.graph = None
            return {"status": "disconnected", "checks": [], "regions": []}

        location_ids = frozenset(ctx.server_locations)
        key = location_ids, ctx.world_settings.get("goal"), ctx.world_settings.get("hard_mode")
        if self.graph_key != key:
            self.graph = Reachability(ctx.world_settings, location_ids)
            self.graph_key = key

        in_logic, tricks = self.graph.evaluate(ctx.items_received) if ctx.history_ready else (set(), set())
        checks = []
        for code in sorted(location_ids):
            location = self.graph.locations.get(code)
            collected = code in ctx.checked_locations
            logic = None
            if ctx.history_ready and location is not None and not collected:
                logic = "in" if code in in_logic or code in tricks else "out"
            checks.append({
                "id": code,
                "source": code - BASE_OFFSET if location else None,
                "name": location.name if location else f"Location {code}",
                "region": location.parent_region.name if location else "Unmapped checks",
                "collected": collected,
                "logic": logic,
                "trick": GARDEN_SKIP if code in tricks and not collected else None,
            })
        inventory = Counter(
            self.graph.item_names[entry.item] for entry in ctx.items_received
            if entry.item in self.graph.item_names and entry.item != BASE_OFFSET + FINAL_BOSS_CLEAR
        ) if ctx.history_ready else None
        return {
            "status": "connected" if ctx.history_ready else "syncing",
            "session": str(hash(ctx.room_scope())),
            "slot_name": ctx.auth or ctx.player_names.get(ctx.slot) or str(ctx.slot),
            "seed_name": ctx.server_seed_name,
            "inventory": [{"name": name, "quantity": inventory[name]}
                          for name in sorted(inventory, key=str.casefold)] if inventory is not None else None,
            "current_room": ctx.current_room,
            "visited_rooms": sorted(ctx.visited_rooms),
            "regions": self.graph.regions,
            "checks": checks,
        }

    def check_host(self, request):
        """Reject requests whose Host does not identify the local tracker."""
        from aiohttp import web

        if request.headers.getall("Host", []) != [self.url.removeprefix("http://")]:
            raise web.HTTPForbidden(text="Open the map from the Momodora RUtM Client.")

    @staticmethod
    def palette_path():
        """Locate the tracker palette file used by the local editor."""
        return Path(user_path("momodora-map", "palette.json"))

    @staticmethod
    def valid_palette(colors):
        """Accept only known area names and CSS hex colors."""
        areas = json.loads(pkgutil.get_data(__package__, "tracker_web/area-colors.json"))
        keys = PALETTE_KEYS | {f"area:{area}" for area in areas}
        return (isinstance(colors, dict) and colors.keys() <= keys
                and all(isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color)
                        for color in colors.values()))

    async def set_palette(self, request):
        """Validate the editor's palette before persisting it."""
        from aiohttp import web

        self.check_host(request)
        if request.headers.get("Origin") != self.url:
            raise web.HTTPForbidden()
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        try:
            colors = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid palette JSON.")
        if not self.valid_palette(colors):
            raise web.HTTPBadRequest(text="Invalid check colors.")
        self.write_json(self.palette_path(), colors)
        return web.json_response(colors, headers={"Cache-Control": "no-store"})

    @staticmethod
    def write_json(path, data):
        """Replace the JSON file after writing the full new document."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
        try:
            temporary.write_text(json.dumps(data), encoding="utf-8")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def mapping_path():
        """Locate the data file shared by the map and room-mapping editor."""
        return Path(user_path("momodora-map", "room-mapping.json"))

    @staticmethod
    def read_mapping():
        """Load the room-to-map data for the local editor."""
        try:
            return json.loads(ProgressMap.mapping_path().read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"version": 1, "revision": 0, "tiles": {}}

    @staticmethod
    def valid_mapping(data):
        """Check the mapping structure and identifier types before accepting browser edits."""
        if (not isinstance(data, dict) or data.keys() != {"version", "revision", "tiles"}
                or data["version"] != 1 or type(data["revision"]) is not int
                or not isinstance(data["tiles"], dict)):
            return False
        layout = json.loads(pkgutil.get_data(__package__, "tracker_web/map-pieces.json"))
        tiles = {f"{left},{top}" for left, top, _ in layout["pieces"]}

        def room_id(value):
            """Check that an edited room ID fits the supported numeric range."""
            return type(value) is int and 0 <= value <= 2147483647

        for tile, entry in data["tiles"].items():
            if (tile not in tiles or not isinstance(entry, dict)
                    or not entry.keys() <= {"room", "exits", "suggestion"}):
                return False
            if "room" in entry and not room_id(entry["room"]):
                return False
            if "exits" in entry and (not isinstance(entry["exits"], list)
                    or any(not isinstance(exit_tile, str) or exit_tile == tile or exit_tile not in tiles
                           for exit_tile in entry["exits"])):
                return False
            if "suggestion" in entry:
                suggestion = entry["suggestion"]
                if (not isinstance(suggestion, dict) or not {"from", "room"} <= suggestion.keys()
                        or not suggestion.keys() <= {"from", "room", "requires"}
                        or not room_id(suggestion["from"]) or not room_id(suggestion["room"])):
                    return False
                if "requires" in suggestion:
                    requires = suggestion["requires"]
                    if (not isinstance(requires, dict)
                            or any(key not in tiles or not room_id(value) for key, value in requires.items())):
                        return False
        return True

    async def set_room_mapping(self, request):
        """Validate and save the local editor's room mapping."""
        from aiohttp import web

        self.check_host(request)
        if request.headers.get("Origin") != self.url:
            raise web.HTTPForbidden()
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        try:
            data = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid room mapping JSON.")
        if not self.valid_mapping(data):
            raise web.HTTPBadRequest(text="Invalid room mapping.")
        if data["revision"] != self.read_mapping()["revision"]:
            raise web.HTTPConflict(text="Mapping changed in another tab.")
        data["revision"] += 1
        self.write_json(self.mapping_path(), data)
        return web.json_response({"revision": data["revision"]}, headers={"Cache-Control": "no-store"})

    async def respond(self, request):
        """Serve tracker state, editor data, and packaged assets from known routes."""
        from aiohttp import web

        self.check_host(request)
        headers = {
            "Cache-Control": "no-store",
            "Cross-Origin-Resource-Policy": "same-origin",
        }
        if request.path == "/palette.json":
            try:
                colors = json.loads(self.palette_path().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                colors = {}
            return web.json_response(colors if self.valid_palette(colors) else {}, headers=headers)
        if request.path == "/state.json":
            return web.json_response(self.snapshot(), headers=headers)
        if request.path not in ASSETS:
            raise web.HTTPNotFound()
        name, content_type = ASSETS[request.path]
        content = pkgutil.get_data(__package__, f"tracker_web/{name}")
        return web.Response(body=content, content_type=content_type, charset="utf-8", headers=headers)
