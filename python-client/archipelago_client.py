"""Momodora integration with Archipelago's standard client window."""
import asyncio
import logging
from uuid import uuid4

from CommonClient import ClientCommandProcessor, CommonContext, get_base_parser, gui_enabled, server_loop
from NetUtils import RawJSONtoTextParser

from .game import GAME, GameWatcher, game_status, inventory_log, managed_item_ids, open_game
from .gameplay import Gameplay
from .Items import get_all_items
from .toasts import send_toast

logger = logging.getLogger("Client")


ITEM_NAMES = {item.code: name for name, item in get_all_items().items()}


# Launcher commands and user-facing inspection.
def item_name(item):
    return ITEM_NAMES.get(item, f"item {item}")


class MomodoraCommands(ClientCommandProcessor):
    def _cmd_game(self):
        """Inspect the attached Momodora 1.07 save."""
        async def display():
            try:
                self.output(await game_status(item_name))
            except (RuntimeError, OSError, asyncio.TimeoutError) as error:
                self.output(str(error) or type(error).__name__)

        asyncio.create_task(display())

    def _cmd_gameplay(self, mode=""):
        """Use /gameplay on to enable experimental pickup, goal, and death handling."""
        if mode in ("on", "off"):
            self.ctx.gameplay_enabled = mode == "on"
            if mode == "on":
                self.ctx.sync_inventory = True
                self.output("Inventory synchronization is on.")
            asyncio.create_task(self.ctx.configure_gameplay())
        self.output(f"Gameplay synchronization is {'on' if self.ctx.gameplay_enabled else 'off'}.")

    def _cmd_toast(self, mode="test"):
        """Show a test toast, or use /toast on or /toast off."""
        if mode in ("on", "off"):
            self.ctx.toasts_enabled = mode == "on"
            self.output(f"Item toasts are {'on' if self.ctx.toasts_enabled else 'off'}.")
        elif mode == "test":
            self.ctx.show_toast("Momodora Archipelago toast test", force=True)
            self.output("Sent a test toast to Momodora.")
        else:
            self.output("Usage: /toast test, /toast on, or /toast off")

    def _cmd_shop(self):
        """Alias for /shops."""
        self._cmd_shops()

    def _cmd_shops(self):
        """Inspect randomized shop placements received from the server."""
        self.ctx.show_shop_placements()

        async def stock():
            try:
                async with open_game() as game:
                    entries = await game.request("shop-stock")
                self.output(f"Live shop source IDs and values: {entries}" if entries else "No shop stock in this room.")
            except (RuntimeError, OSError, asyncio.TimeoutError) as error:
                self.output(str(error) or type(error).__name__)

        asyncio.create_task(stock())

    def _cmd_inventory_sync(self, mode=""):
        """Use /inventory_sync on to enable inventory recovery or off to disable it."""
        if mode in ("on", "off"):
            self.ctx.sync_inventory = mode == "on"
        self.output(f"Automatic inventory restoration is {'on' if self.ctx.sync_inventory else 'off'}.")


# Room lifecycle, history tracking, and launcher integration.
class MomodoraContext(CommonContext):
    game = GAME
    items_handling = 7
    command_processor = MomodoraCommands

    def __init__(self, address, password):
        super().__init__(address, password)
        self.base_offset = None
        self.history_ready = False
        self.sync_inventory = False
        self.history_length = 0
        self.history_probe = None
        self.world_settings = {}
        self.gameplay_enabled = False
        self.toasts_enabled = True
        self.toast_parser = RawJSONtoTextParser(self)
        self.inventory_watcher = None
        self.gameplay = Gameplay(self, logger.info)

    def show_toast(self, message, *spans, force=False):
        if self.toasts_enabled or force:
            try:
                send_toast(message, *spans)
            except OSError as error:
                logger.warning("Could not deliver the Momodora toast: %s", error)

    def toast_span(self, text, **fields):
        node = {"text": text, **fields}
        name = self.toast_parser.handle_node(node)
        return " ".join(name.split()), node["color"]

    def toast_player(self, slot):
        if slot in self.player_names:
            return self.toast_span(str(slot), type="player_id")
        return self.toast_span("Archipelago" if slot == 0 else str(slot), type="player_name")

    def toast_location(self, location):
        placement = self.locations_info.get(location)
        if placement:
            item = self.toast_span(str(placement.item), type="item_id",
                                   player=placement.player, flags=placement.flags)
            if self.slot_concerns_self(placement.player):
                if self.inventory_watcher and self.toasts_enabled and self.base_offset is not None:
                    self.inventory_watcher.note_deliveries([placement.item - self.base_offset])
                self.show_toast("Found ", item)
            else:
                self.show_toast("Sent ", item, (" to ", None), self.toast_player(placement.player))
        else:
            name = self.location_names.lookup_in_slot(location, self.slot)
            self.show_toast(f"Checked {name}")

    def toast_restored(self, names):
        if len(names) > 3:
            self.show_toast(f"Restored {len(names)} Archipelago item types")
            return
        flags = {}
        if self.base_offset is not None:
            flags = {item_name(entry.item - self.base_offset): entry.flags for entry in self.items_received}
        spans = []
        for name in names:
            if spans:
                spans.append((", ", None))
            spans.append(self.toast_span(name, type="item_name", flags=flags.get(name, 0)))
        self.show_toast("Restored ", *spans)

    def toast_received(self, first):
        new_items = [entry for entry in self.items_received[first:]
                     if entry.player != self.slot and entry.item - self.base_offset != 55]
        if self.inventory_watcher and self.toasts_enabled:
            self.inventory_watcher.note_deliveries(entry.item - self.base_offset for entry in new_items)
        if len(new_items) > 4:
            self.show_toast(f"Received {len(new_items)} Archipelago items")
            return
        for entry in new_items:
            item = self.toast_span(item_name(entry.item - self.base_offset), type="item_name", flags=entry.flags)
            self.show_toast("Received ", item, (" from ", None), self.toast_player(entry.player))

    async def configure_gameplay(self):
        await self.update_death_link(self.gameplay_enabled and bool(self.world_settings.get("deathlink")))
        if self.slot is not None and self.base_offset is not None:
            wanted = {self.base_offset + index for index in range(84)}
            locations = sorted(wanted & (self.checked_locations | self.missing_locations))
            if locations:
                await self.send_msgs([{"cmd": "LocationScouts", "locations": locations, "create_as_hint": 0}])

    async def probe_item_history(self, key):
        await self.send_msgs([{"cmd": "Get", "keys": [key]}])

    def show_shop_placements(self):
        if self.base_offset is None:
            logger.info("Connect to a Momodora slot first.")
            return
        for location in sorted(self.locations_info):
            if 8 <= location - self.base_offset <= 19:
                placement = self.locations_info[location]
                logger.info("%s: %s for %s (%s)",
                            self.location_names.lookup_in_slot(location, self.slot),
                            self.item_names.lookup_in_slot(placement.item, placement.player),
                            self.player_names.get(placement.player, placement.player),
                            "checked" if location in self.checked_locations else "available")

    def on_deathlink(self, data):
        super().on_deathlink(data)
        if self.gameplay_enabled:
            self.gameplay.linked_death = data.get("source", "another player")

    async def server_auth(self, password_requested=False):
        if password_requested and not self.password:
            await super().server_auth(password_requested)
        await self.get_username()
        await self.send_connect()

    def on_package(self, cmd, args):
        if cmd == "Connected":
            self.world_settings = args.get("slot_data", {})
            self.base_offset = self.world_settings.get("base_offset")
            asyncio.create_task(self.configure_gameplay())
            self.history_ready = False
            self.history_length = 0
            if self.inventory_watcher:
                self.inventory_watcher.announced_deliveries.clear()
            self.history_probe = "momo4_history_" + uuid4().hex
            asyncio.create_task(self.probe_item_history(self.history_probe))
        elif cmd == "Retrieved" and self.history_probe in args.get("keys", {}):
            # The server sends initial ReceivedItems before replying to Get.
            # An empty history has no ReceivedItems packet.
            if not self.items_received:
                self.history_ready = True
            self.history_probe = None
        elif cmd == "ReceivedItems":
            index = args["index"]
            if index == 0 or (self.history_ready and index == self.history_length):
                live = self.history_ready and index == self.history_length
                self.history_ready = True
                self.history_length = index + len(args["items"])
                if live and self.base_offset is not None:
                    self.toast_received(index)
            else:
                self.history_ready = False
                self.history_probe = None
        super().on_package(cmd, args)

    async def disconnect(self, allow_autoreconnect=False):
        self.history_ready = False
        self.base_offset = None
        self.history_length = 0
        self.history_probe = None
        await super().disconnect(allow_autoreconnect)

    def managed_items(self):
        if self.base_offset is None:
            return set()
        locations = {location - self.base_offset for location in self.server_locations}
        return managed_item_ids(self.world_settings, locations)

    def earned_items(self):
        if self.server and self.history_ready and self.base_offset is not None:
            return [entry.item - self.base_offset for entry in self.items_received]
        return None

    def make_gui(self):
        from kvui import GameManager

        class MomodoraManager(GameManager):
            base_title = "Archipelago Momodora Client"

        return MomodoraManager


# Start and stop the server connection and local game watchers together.
async def main(args):
    context = MomodoraContext(args.connect, args.password)
    context.auth = args.name
    context.server_task = asyncio.create_task(server_loop(context), name="Archipelago server")
    audit = None
    try:
        path, audit = inventory_log()
        audit("client started")
        logger.info("Inventory diagnostics: %s", path)
    except OSError as error:
        logger.warning("Could not open inventory diagnostics: %s", error)

    context.inventory_watcher = GameWatcher(
        context.earned_items, logger.info, lambda: context.sync_inventory, item_name,
        audit=audit, managed_items=context.managed_items, on_restore=context.toast_restored,
    )
    watcher_task = asyncio.create_task(context.inventory_watcher.run(), name="Momodora game watcher")
    gameplay_task = asyncio.create_task(context.gameplay.run(), name="Momodora gameplay watcher")
    try:
        if gui_enabled:
            context.run_gui()
        context.run_cli()
        await context.exit_event.wait()
    finally:
        watcher_task.cancel()
        gameplay_task.cancel()
        await asyncio.gather(watcher_task, gameplay_task, return_exceptions=True)
        if context.gameplay.shop_stock:
            try:
                await context.gameplay.restore_shop()
            except (RuntimeError, OSError, asyncio.TimeoutError):
                logger.warning("Could not restore shop stock. Restart Momodora to restore the native stock.")
        await context.shutdown()


def run(*args):
    parser = get_base_parser(description="Momodora 1.07 Archipelago Client")
    parser.add_argument("--name", help="Slot name")
    asyncio.run(main(parser.parse_args(args)))
