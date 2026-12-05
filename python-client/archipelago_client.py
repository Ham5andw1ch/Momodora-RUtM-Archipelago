"""Momodora integration with Archipelago's standard client window."""
import asyncio
import logging

from CommonClient import ClientCommandProcessor, CommonContext, get_base_parser, gui_enabled, server_loop

from .game import GAME, GameWatcher, game_status, inventory_log
from .Items import get_all_items

logger = logging.getLogger("Client")


ITEM_NAMES = {item.code: name for name, item in get_all_items().items()}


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

    def _cmd_inventory_sync(self, mode=""):
        """Use /inventory_sync on to enable inventory recovery or off to disable it."""
        if mode in ("on", "off"):
            self.ctx.sync_inventory = mode == "on"
        self.output(f"Automatic inventory restoration is {'on' if self.ctx.sync_inventory else 'off'}.")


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

    async def server_auth(self, password_requested=False):
        if password_requested and not self.password:
            await super().server_auth(password_requested)
        await self.get_username()
        await self.send_connect()

    def on_package(self, cmd, args):
        if cmd == "Connected":
            self.base_offset = args.get("slot_data", {}).get("base_offset")
            self.history_ready = False
            self.history_length = 0
        elif cmd == "ReceivedItems":
            index = args["index"]
            if index == 0 or (self.history_ready and index == self.history_length):
                self.history_ready = True
                self.history_length = index + len(args["items"])
            else:
                self.history_ready = False
        super().on_package(cmd, args)

    async def disconnect(self, allow_autoreconnect=False):
        self.history_ready = False
        self.base_offset = None
        self.history_length = 0
        await super().disconnect(allow_autoreconnect)

    def earned_items(self):
        if self.server and self.history_ready and self.base_offset is not None:
            return [entry.item - self.base_offset for entry in self.items_received]
        return None

    def make_gui(self):
        from kvui import GameManager

        class MomodoraManager(GameManager):
            base_title = "Archipelago Momodora Client"

        return MomodoraManager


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

    watcher = GameWatcher(context.earned_items, logger.info, lambda: context.sync_inventory, item_name, audit=audit)
    watcher_task = asyncio.create_task(watcher.run(), name="Momodora game watcher")
    try:
        if gui_enabled:
            context.run_gui()
        context.run_cli()
        await context.exit_event.wait()
    finally:
        watcher_task.cancel()
        await asyncio.gather(watcher_task, return_exceptions=True)
        await context.shutdown()


def run(*args):
    parser = get_base_parser(description="Momodora 1.07 Archipelago Client")
    parser.add_argument("--name", help="Slot name")
    asyncio.run(main(parser.parse_args(args)))
