"""Own the Launcher session and translate Archipelago packets into shared room state. The gameplay and inventory watchers consume that state and the Item Tracker presents it in the browser."""
import asyncio
import logging
import webbrowser
from uuid import uuid4

from CommonClient import CommonContext, get_base_parser, gui_enabled, server_loop
from NetUtils import RawJSONtoTextParser
from websockets.exceptions import ConnectionClosed

from .bridge import GameplaySync
from .constants import GAME
from .diagnostics import inventory_log
from .inventory import GameWatcher
from .item_policy import managed_item_ids
from .munny import MunnySync
from .gameplay import Gameplay
from .commands import MomodoraCommands, item_name
from .toasts import send_toast

logger = logging.getLogger("Client")
LIVE_MAP_ENABLED = True
FOUND_TOAST_ENABLED = False  # Native pickup dialogue shows the local reward.



# Room lifecycle, history tracking, and launcher integration.
class MomodoraContext(CommonContext):
    game = GAME
    items_handling = 7
    command_processor = MomodoraCommands

    def __init__(self, address, password):
        """Initialize the room, tracker, and history fields before a server session exists."""
        super().__init__(address, password)
        self.progress_map = None
        if LIVE_MAP_ENABLED:
            from .tracker import ProgressMap

            self.progress_map = ProgressMap(self)
        self.position_session = None
        self.sent_room = -1
        self.current_room = None
        self.visit_scope = None
        self.visits_ready = False
        self.visited_rooms = set()
        self.pending_visits = set()
        self.sent_visits = set()
        self.base_offset = None
        self.history_ready = False
        self.gameplay_sync = GameplaySync()
        self.history_length = 0
        self.history_probe = None
        self.munny = None
        self.world_settings = {}
        self.verbose = False
        self.toasts_enabled = True
        self.toast_parser = RawJSONtoTextParser(self)
        self.inventory_watcher = None
        self.gameplay = Gameplay(self, self.report)
        self.confirmation_scope = None
        self.confirmed_checks = set()
        self.last_confirmed_check = None

    def report(self, message):
        """Expose watcher diagnostics in the console when verbose output is enabled."""
        if self.verbose:
            logger.info(message)

    async def open_map(self):
        """Start or reuse the loopback Item Tracker and open its browser view."""
        if self.progress_map is None:
            logger.info("The live map is disabled in this build.")
            return
        try:
            url = await self.progress_map.start()
        except (ImportError, OSError) as error:
            logger.error("Could not start the Item Tracker: %s", error)
            return
        logger.info("Item Tracker: %s", url)
        await asyncio.to_thread(webbrowser.open, url)

    def show_toast(self, message, *spans, force=False):
        """Route notifications to the game overlay without making UDP delivery a room failure."""
        if self.gameplay_sync.enabled and (self.toasts_enabled or force):
            try:
                send_toast(message, *spans)
            except OSError as error:
                logger.warning("Could not deliver the Momodora toast: %s", error)

    def toast_span(self, text, **fields):
        """Attach a color when Archipelago supplies presentation metadata for the span."""
        node = {"text": text, **fields}
        name = self.toast_parser.handle_node(node)
        return " ".join(name.split()), node["color"]

    def toast_player(self, slot):
        """Resolve a player's display name for an in-game message."""
        if slot in self.player_names:
            return self.toast_span(str(slot), type="player_id")
        return self.toast_span("Archipelago" if slot == 0 else str(slot), type="player_name")

    def toast_location(self, location):
        """Notify the player when a reported location is confirmed by the server."""
        placement = self.locations_info.get(location)
        if placement:
            item = self.toast_span(str(placement.item), type="item_id",
                                   player=placement.player, flags=placement.flags)
            if self.slot_concerns_self(placement.player):
                if self.inventory_watcher and self.toasts_enabled and self.base_offset is not None:
                    self.inventory_watcher.note_deliveries([placement.item - self.base_offset])
                if FOUND_TOAST_ENABLED:
                    self.show_toast("Found ", item)
            else:
                self.show_toast("Sent ", item, (" to ", None), self.toast_player(placement.player))
        else:
            name = self.location_names.lookup_in_slot(location, self.slot)
            self.show_toast(f"Checked {name}")

    def toast_attached(self):
        """Send the attachment notification even when item toasts are disabled."""
        self.show_toast("Momodora RUtM Client connected to the game", force=True)

    def toast_restored(self, names):
        """Summarize inventory restored to the loaded save without flooding the overlay."""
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
        """Notify for new deliveries after the initial history has been accounted for."""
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
        """Enable the slot's DeathLink settings and request scout data for native labels."""
        await self.update_death_link(bool(self.world_settings.get("deathlink")))
        if self.slot is not None and self.base_offset is not None:
            wanted = {self.base_offset + index for index in range(84)}
            locations = sorted(wanted & (self.checked_locations | self.missing_locations))
            if locations:
                await self.send_msgs([{"cmd": "LocationScouts", "locations": locations, "create_as_hint": 0}])

    async def probe_room_state(self, key, munny):
        """Request stored room values and the probe used to settle an empty item history."""
        if munny.active:
            keys = [key, munny.key]
            if self.position_session is not None:
                keys.append(self.visits_key)
            await self.send_msgs([{"cmd": "Get", "keys": keys}])

    def show_shop_placements(self):
        """Report the locations and placements currently known for the shop."""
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
        """Hand off a death event for application when the game can accept the write."""
        super().on_deathlink(data)
        if self.gameplay_sync.enabled and self.slot is not None and self.world_settings.get("deathlink"):
            self.gameplay.linked_death = data.get("source", "another player")

    async def server_auth(self, password_requested=False):
        """Authenticate the selected Momodora slot through CommonContext."""
        if password_requested and not self.password:
            await super().server_auth(password_requested)
        await self.get_username()
        await self.send_connect()

    def room_scope(self):
        """Identify the authenticated world slot independently of temporary disconnects."""
        return (self.server_address, self.server_seed_name, self.team, self.slot)

    @property
    def position_key(self):
        """Build the per-team and per-slot key for the latest game room."""
        return f"momo4_current_room_{self.team}_{self.slot}"

    @property
    def visits_key(self):
        """Build the per-team and per-slot key for the persistent explored room set."""
        return f"momo4_visited_rooms_{self.team}_{self.slot}"

    def observe_visits(self, value):
        """Merge server-confirmed visits while retaining locally observed ones awaiting storage."""
        if isinstance(value, dict):
            self.visited_rooms.update(
                int(room) for room, visited in value.items()
                if visited is True and isinstance(room, str) and len(room) <= 10
                and room.isascii() and room.isdecimal() and int(room) <= 2147483647
            )
        self.pending_visits.difference_update(self.visited_rooms)
        self.sent_visits.difference_update(self.visited_rooms)

    async def publish_room(self, room):
        """Update live position and explored rooms using separate server operations."""
        session = self.position_session
        if session is None or self.base_offset is None:
            return
        if room is not None and room not in self.visited_rooms:
            self.pending_visits.add(room)

        packets = []
        new_visits = self.pending_visits - self.sent_visits if self.visits_ready else set()
        if new_visits:
            packets.append({
                "cmd": "Set", "key": self.visits_key, "default": {}, "want_reply": True,
                "operations": [{"operation": "update", "value": {str(room): True for room in new_visits}}],
                "position_session": session,
            })
        if room != self.sent_room:
            packets.append({
                "cmd": "Set", "key": self.position_key, "default": None, "want_reply": True,
                "operations": [{"operation": "replace", "value": room}], "position_session": session,
            })
        if not packets:
            return
        try:
            await self.send_msgs(packets)
        except ConnectionClosed:
            return
        if self.position_session == session:
            self.sent_visits.update(new_visits & self.pending_visits)
            self.sent_room = room

    def observe_confirmations(self, locations):
        """Accumulate newly confirmed locations for the current world scope."""
        # AP sends a batch of IDs without individual confirmation timestamps.
        for location in locations:
            if location in self.server_locations and location not in self.confirmed_checks:
                self.last_confirmed_check = location
                self.confirmed_checks.add(location)

    def on_package(self, cmd, args):
        """Update history and room state before the watchers act on the next poll."""
        if self.munny:
            self.munny.receive(cmd, args)
        if cmd == "Connected":
            self.position_session = uuid4().hex if LIVE_MAP_ENABLED else None
            self.sent_room = -1
            self.current_room = None
            scope = self.room_scope()
            if self.visit_scope != scope:
                self.pending_visits.clear()
                self.visit_scope = scope
            self.visits_ready = False
            self.visited_rooms.clear()
            self.sent_visits.clear()
            save_sync = bool(args.get("slot_data", {}).get("save_sync"))
            if self.munny and self.confirmation_scope == scope and self.munny.save_sync == save_sync and save_sync:
                self.munny.reconnect()
            else:
                if self.munny:
                    self.munny.active = False
                self.munny = MunnySync(self.team, self.slot, self.send_msgs, save_sync=save_sync)
            self.gameplay.linked_death = None
            if not self.gameplay.save_sync or self.gameplay.scope != self.room_scope():
                self.gameplay.previous = None
            self.gameplay.shop_dialogue_checks.clear()
            if self.confirmation_scope != scope:
                self.confirmation_scope = scope
                self.last_confirmed_check = None
                self.confirmed_checks = set(self.checked_locations)
            else:
                self.observe_confirmations(args["checked_locations"])
                self.confirmed_checks = set(self.checked_locations)
            self.world_settings = args.get("slot_data", {})
            self.base_offset = self.world_settings.get("base_offset")
            asyncio.create_task(self.configure_gameplay())
            # Connected supplies slot settings but not proof that item replay is
            # complete. A premature trim could remove items the player still owns.
            self.history_ready = False
            self.history_length = 0
            if self.inventory_watcher:
                self.inventory_watcher.invalidate_sync()
                self.inventory_watcher.announced_deliveries.clear()
            self.history_probe = "momo4_history_" + uuid4().hex
            asyncio.create_task(self.probe_room_state(self.history_probe, self.munny))
        # Position replies can arrive after a reconnect. Only the active
        # position session may update the map marker or explored rooms.
        elif (cmd == "SetReply" and self.position_session is not None
              and args.get("position_session") == self.position_session):
            value = args.get("value")
            if args.get("key") == self.position_key:
                self.current_room = value if self.gameplay_sync.enabled and type(value) is int and value >= 0 else None
            elif args.get("key") == self.visits_key:
                self.observe_visits(value)
        elif cmd == "RoomUpdate":
            self.observe_confirmations(args.get("checked_locations", ()))
        elif cmd == "Retrieved":
            keys = args.get("keys", {})
            if self.position_session is not None and self.visits_key in keys:
                self.observe_visits(keys[self.visits_key])
                self.visits_ready = True
            if self.history_probe in keys:
                # The server sends initial ReceivedItems before replying to Get.
                # An empty history has no ReceivedItems packet.
                if not self.items_received:
                    self.history_ready = True
                    if self.inventory_watcher:
                        self.inventory_watcher.invalidate_sync()
                self.history_probe = None
        elif cmd == "ReceivedItems":
            if args["items"] and self.inventory_watcher:
                self.inventory_watcher.invalidate_sync()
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
        """Invalidate game synchronization while the server session is offline."""
        self.position_session = None
        self.current_room = None
        if self.munny:
            self.munny.active = False
        self.gameplay.linked_death = None
        self.history_ready = False
        self.base_offset = None
        self.history_length = 0
        self.history_probe = None
        await super().disconnect(allow_autoreconnect)

    def managed_items(self):
        """Resolve the item IDs the watcher may trim for the current slot settings."""
        if self.base_offset is None:
            return set()
        locations = {location - self.base_offset for location in self.server_locations}
        return managed_item_ids(self.world_settings, locations)

    def earned_items(self):
        """Expose local item IDs only after the full room history is ready."""
        if self.server and self.history_ready and self.base_offset is not None:
            return [entry.item - self.base_offset for entry in self.items_received]
        return None

    async def set_gameplay_sync(self, enabled):
        """Change the bridge gate and reset live observations before the next poll."""
        async def pause(connect):
            """Reset live observations even if the game defers native cleanup."""
            try:
                await self.gameplay.pause(connect)
            finally:
                if self.inventory_watcher:
                    self.inventory_watcher.invalidate_sync()
                    self.inventory_watcher.reset_inventory_tracking()
                if self.munny:
                    self.munny.save_loaded = False
                    self.munny.deaths = None
                self.current_room = None

        try:
            await self.gameplay_sync.set_enabled(enabled, pause)
        finally:
            if not enabled and not self.gameplay_sync.enabled:
                await self.publish_room(None)

    def readiness(self, connected, watcher):
        """Report the first prerequisite blocking normal play."""
        if not self.gameplay_sync.enabled:
            return "Gameplay sync off. Use /gameplay_sync on to resume."
        if not connected:
            return "Waiting for room. Connect to your Momodora slot."
        if not watcher or not watcher.bridge_connected:
            return "Memory Bridge unavailable. Start Momodora and the Memory Bridge."
        if watcher.game_version == "Unsupported":
            return "Unsupported game version. Launch Momodora 1.07."
        if watcher.bridge_writable is False:
            return "Bridge is read-only. Restart it with --write."
        if watcher.game_version is None:
            return "Waiting for game. Launch Momodora 1.07."
        if not watcher.loaded_on_previous_poll:
            return "At the title screen. Load a save or start a new game."
        if not self.history_ready:
            return "Waiting for room items. Inventory sync will start automatically."
        if watcher.inventory_state == "Paused during dialogue":
            return "Close dialogue to resume inventory sync."
        if watcher.inventory_state not in {"In sync", "Sync blocked"}:
            return "Restoring inventory. Wait for sync to finish."
        return None

    def status_panel(self):
        """Combine room, game, and inventory observations into summary and detail rows."""
        connected = bool(self.server and self.slot is not None and self.base_offset is not None)
        watcher = self.inventory_watcher
        gameplay = self.gameplay
        same_scope = connected and gameplay.scope == self.room_scope()
        version = watcher.game_version if watcher else None
        if connected:
            slot = self.player_names.get(self.slot, self.auth or self.slot)
            connection = f"Connected · {slot}"
        else:
            connection = "Awaiting slot" if self.server else "Disconnected"
        if version == "1.07":
            connection += f" · Momodora {version}"
        action = self.readiness(connected, watcher)
        lines = [connection, action or "Game ready."]

        if connected:
            enabled = self.server_locations
            confirmed = self.checked_locations & enabled
            pending = (gameplay.pending_checks & self.missing_locations) if same_scope else set()
            checks = f"Checks {len(confirmed)}/{len(enabled)} confirmed · {len(pending)} pending"
            if same_scope and gameplay.save_sync:
                checks += f" · {len(gameplay.temporary_checks)} temporary"
        else:
            checks = "Checks unavailable"
        lines.append(checks)

        build = watcher.bridge_build if watcher else None
        pid = watcher.process if watcher else None
        bridge = "connected" if watcher and watcher.bridge_connected else "unavailable"
        if not self.gameplay_sync.enabled:
            bridge = "paused"
        writable = watcher.bridge_writable if watcher else None
        writes = {True: "write enabled", False: "read-only", None: "write status unknown"}[writable]
        if watcher and watcher.loaded_on_previous_poll:
            save = "Save loaded"
        elif version == "1.07":
            save = "No save loaded"
        else:
            save = "Save unknown"
        inventory = watcher.inventory_state if connected and watcher else "Waiting for room"
        if connected and not self.gameplay_sync.enabled:
            inventory = "Paused"
        details = [
            f"Game {version or 'unknown'} · Bridge {bridge}, {writes}",
            f"{save} · Inventory sync: {inventory.lower()}",
            f"Bridge build {build or 'unknown'} · Game PID {pid or '—'}",
        ]
        if connected:
            details.insert(0, f"Archipelago slot {self.slot} · Seed {self.server_seed_name or 'unknown'}")
        if inventory == "Sync blocked":
            details.append("Inventory sync blocked. Close menus and check the bridge errors below.")
        if watcher:
            details += [message for message in (watcher.bridge_error, watcher.last_trim_error,
                                                *sorted(set(watcher.failures.values()))) if message]
        if same_scope and gameplay.last_error:
            details.append(f"Gameplay bridge · {gameplay.last_error}")
        details.append("Use /game for live inventory and /shops for randomized stock.")
        return "\n".join(lines), "\n".join(details)

    def make_gui(self):
        """Extend the shared Archipelago window with Momodora status and tracker controls."""
        from kvui import GameManager  # Set up Archipelago's frozen Kivy environment first.

        from kivy.clock import Clock
        from kivy.metrics import dp
        from kivy.uix.boxlayout import BoxLayout
        from kivymd.uix.button import MDButton, MDButtonText
        from kivymd.uix.label import MDLabel

        class MomodoraManager(GameManager):
            base_title = "Archipelago Momodora RUtM Client"

            def build(self):
                """Add the Momodora status controls to the standard Archipelago window."""
                root = super().build()
                panel = BoxLayout(orientation="vertical", size_hint_y=None, padding=(dp(10), dp(3)))
                panel.bind(minimum_height=panel.setter("height"))
                summary = MDLabel(size_hint_y=None, halign="left")
                summary.bind(width=lambda label, width: setattr(label, "text_size", (width, None)),
                             texture_size=lambda label, size: setattr(label, "height", size[1]))
                panel.add_widget(summary)

                button_text = MDButtonText(text="Details")
                button = MDButton(button_text, style="text", size_hint_y=None, height=dp(32))
                actions = BoxLayout(size_hint_y=None, height=dp(32))
                actions.add_widget(button)
                if self.ctx.progress_map is not None:
                    map_button = MDButton(MDButtonText(text="Open Map"), style="text")
                    map_button.bind(on_release=lambda _button: asyncio.create_task(self.ctx.open_map()))
                    actions.add_widget(map_button)
                panel.add_widget(actions)
                details = MDLabel(size_hint_y=None, halign="left")

                def refresh(_dt=0):
                    """Refresh labels using the current context while the GUI is active."""
                    overview, diagnostic = self.ctx.status_panel()
                    summary.text = overview
                    if details.parent:
                        details.text = diagnostic

                def toggle_details(_button):
                    """Show or hide the diagnostic detail rows."""
                    if details.parent:
                        panel.remove_widget(details)
                        button_text.text = "Details"
                    else:
                        panel.add_widget(details)
                        button_text.text = "Hide details"
                        refresh()

                details.bind(width=lambda label, width: setattr(label, "text_size", (width, None)),
                             texture_size=lambda label, size: setattr(label, "height", size[1]))
                button.bind(on_release=toggle_details)
                self.grid.add_widget(panel, index=2)
                refresh()
                self.status_refresh = Clock.schedule_interval(refresh, 0.25)
                return root

            def on_stop(self):
                """Cancel the scheduled status refresh before the window is destroyed."""
                refresh = getattr(self, "status_refresh", None)
                if refresh is not None:
                    refresh.cancel()
                super().on_stop()

        return MomodoraManager


# Start and stop the server connection and local game watchers together.
async def main(args):
    """Start the server loop and both game watchers under one Launcher context."""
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
        context.earned_items, context.report, lambda: context.gameplay_sync.enabled, item_name,
        audit=audit, managed_items=context.managed_items, on_restore=context.toast_restored,
        on_attach=context.toast_attached, munny_sync=lambda: context.munny,
        trim_guard=context.gameplay.trim_guard, temporary_items=context.gameplay.temporary_items,
        open_game_func=context.gameplay_sync.open_game, poll_enabled=lambda: context.gameplay_sync.enabled,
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
        if context.gameplay_sync.enabled and context.gameplay.shop_stock:
            try:
                await context.gameplay.restore_shop()
            except (RuntimeError, OSError, asyncio.TimeoutError):
                logger.warning("Could not restore shop stock. Restart Momodora to restore the native stock.")
        if context.progress_map is not None:
            await context.progress_map.close()
        await context.shutdown()


def run(*args):
    """Parse CommonClient arguments and enter the Launcher event loop."""
    parser = get_base_parser(description="Momodora RUtM 1.07 Archipelago Client")
    parser.add_argument("--name", help="Slot name")
    asyncio.run(main(parser.parse_args(args)))
