"""User-facing Momodora Launcher command processor."""
import asyncio

from CommonClient import ClientCommandProcessor

try:
    from .diagnostics import game_status
except ImportError:
    from diagnostics import game_status

from .Items import get_all_items

ITEM_NAMES = {item.code: name for name, item in get_all_items().items()}


def item_name(item):
    """Resolve a known local item ID and keep unknown IDs visible for diagnostics."""
    return ITEM_NAMES.get(item, f"item {item}")


class MomodoraCommands(ClientCommandProcessor):
    def _cmd_map(self):
        """Open the live Item Tracker in your browser."""
        asyncio.create_task(self.ctx.open_map())
        return True

    def _cmd_game(self):
        """Inspect the attached Momodora 1.07 save."""
        async def display():
            """Run the bridge inspection asynchronously so the console stays responsive."""
            try:
                self.output(await game_status(item_name, connect=self.ctx.gameplay_sync.open_game))
            except (RuntimeError, OSError, asyncio.TimeoutError) as error:
                self.output(str(error) or type(error).__name__)

        asyncio.create_task(display())

    def _cmd_toast(self, mode="test"):
        """Show a test toast, or use /toast on or /toast off."""
        if mode in ("on", "off"):
            self.ctx.toasts_enabled = mode == "on"
            self.output(f"Item toasts are {'on' if self.ctx.toasts_enabled else 'off'}.")
        elif mode == "test" and not self.ctx.gameplay_sync.enabled:
            self.output("Gameplay sync is off.")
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
            """Report the raw source IDs and values from the current shop room."""
            try:
                async with self.ctx.gameplay_sync.open_game() as game:
                    entries = await game.request("shop-stock")
                self.output(f"Live shop source IDs and values: {entries}" if entries else "No shop stock in this room.")
            except (RuntimeError, OSError, asyncio.TimeoutError) as error:
                self.output(str(error) or type(error).__name__)

        asyncio.create_task(stock())

    def _cmd_gameplay_sync(self, mode=""):
        """Use /gameplay_sync off to inspect a vanilla save and on to resume."""
        if not mode:
            self.output(f"Gameplay sync is {'on' if self.ctx.gameplay_sync.enabled else 'off'}.")
            return
        if mode not in {"on", "off"}:
            self.output("Usage: /gameplay_sync on or /gameplay_sync off.")
            return

        async def change():
            """Report completion only after the last bridge session and cleanup finish."""
            try:
                await self.ctx.set_gameplay_sync(mode == "on")
            except (RuntimeError, OSError, asyncio.TimeoutError) as error:
                self.output(f"Gameplay sync is off, but cleanup failed: {error}. Restart Momodora before loading a vanilla save.")
            else:
                self.output(f"Gameplay sync is {mode}.")

        asyncio.create_task(change())

    def _cmd_verbose(self, mode=""):
        """Use /verbose on or /verbose off to show or hide watcher messages."""
        if mode in ("on", "off"):
            self.ctx.verbose = mode == "on"
        elif mode:
            self.output("Usage: /verbose on or /verbose off")
            return
        self.output(f"Verbose logging is {'on' if self.ctx.verbose else 'off'}.")
