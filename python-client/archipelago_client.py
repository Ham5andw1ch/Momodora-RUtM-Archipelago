"""Momodora integration with Archipelago's standard client window."""
import asyncio
import logging
import webbrowser
from uuid import uuid4

from CommonClient import ClientCommandProcessor, CommonContext, get_base_parser, gui_enabled, server_loop
from NetUtils import RawJSONtoTextParser
from websockets.exceptions import ConnectionClosed

from .game import GAME, GameWatcher, MunnySync, game_status, inventory_log, managed_item_ids, open_game
from .gameplay import FINAL_BOSS_LOCATION, FRESH_SPRING_LEAF, LOCATION_NAMES, Gameplay
from .Items import get_all_items
from .toasts import send_toast

logger = logging.getLogger("Client")
LIVE_MAP_ENABLED = True
FOUND_TOAST_ENABLED = False  # Native pickup dialogue shows the local reward.


ITEM_NAMES = {item.code: name for name, item in get_all_items().items()}


# Launcher commands and user-facing inspection.
def item_name(item):
    return ITEM_NAMES.get(item, f"item {item}")


class MomodoraCommands(ClientCommandProcessor):
    def _cmd_map(self):
        """Open the live Momodora progress map in your browser."""
        asyncio.create_task(self.ctx.open_map())
        return True

    def _cmd_game(self):
        """Inspect the attached Momodora 1.07 save."""
        async def display():
            try:
                self.output(await game_status(item_name))
            except (RuntimeError, OSError, asyncio.TimeoutError) as error:
                self.output(str(error) or type(error).__name__)

        asyncio.create_task(display())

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
            if self.ctx.inventory_watcher:
                self.ctx.inventory_watcher.invalidate_sync()
        self.output(f"Automatic inventory restoration is {'on' if self.ctx.sync_inventory else 'off'}.")


# Room lifecycle, history tracking, and launcher integration.
class MomodoraContext(CommonContext):
    game = GAME
    items_handling = 7
    command_processor = MomodoraCommands

    def __init__(self, address, password):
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
        self.sync_inventory = True
        self.history_length = 0
        self.history_probe = None
        self.munny = None
        self.world_settings = {}
        self.toasts_enabled = True
        self.toast_parser = RawJSONtoTextParser(self)
        self.inventory_watcher = None
        self.gameplay = Gameplay(self, logger.info)
        self.confirmation_scope = None
        self.confirmed_checks = set()
        self.last_confirmed_check = None

    async def open_map(self):
        if self.progress_map is None:
            logger.info("The live map is disabled in this build.")
            return
        try:
            url = await self.progress_map.start()
        except (ImportError, OSError) as error:
            logger.error("Could not start the progress map: %s", error)
            return
        logger.info("Momodora progress map: %s", url)
        await asyncio.to_thread(webbrowser.open, url)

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
                if FOUND_TOAST_ENABLED:
                    self.show_toast("Found ", item)
            else:
                self.show_toast("Sent ", item, (" to ", None), self.toast_player(placement.player))
        else:
            name = self.location_names.lookup_in_slot(location, self.slot)
            self.show_toast(f"Checked {name}")

    def toast_attached(self):
        self.show_toast("Momodora RUtM Client connected to the game", force=True)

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
        await self.update_death_link(bool(self.world_settings.get("deathlink")))
        if self.slot is not None and self.base_offset is not None:
            wanted = {self.base_offset + index for index in range(84)}
            locations = sorted(wanted & (self.checked_locations | self.missing_locations))
            if locations:
                await self.send_msgs([{"cmd": "LocationScouts", "locations": locations, "create_as_hint": 0}])

    async def probe_room_state(self, key, munny):
        if munny.active:
            keys = [key, munny.key]
            if self.position_session is not None:
                keys.append(self.visits_key)
            await self.send_msgs([{"cmd": "Get", "keys": keys}])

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
        if self.slot is not None and self.world_settings.get("deathlink"):
            self.gameplay.linked_death = data.get("source", "another player")

    async def server_auth(self, password_requested=False):
        if password_requested and not self.password:
            await super().server_auth(password_requested)
        await self.get_username()
        await self.send_connect()

    def room_scope(self):
        return (self.server_address, self.server_seed_name, self.team, self.slot)

    @property
    def position_key(self):
        return f"momo4_current_room_{self.team}_{self.slot}"

    @property
    def visits_key(self):
        return f"momo4_visited_rooms_{self.team}_{self.slot}"

    def observe_visits(self, value):
        if isinstance(value, dict):
            self.visited_rooms.update(
                int(room) for room, visited in value.items()
                if visited is True and isinstance(room, str) and len(room) <= 10
                and room.isascii() and room.isdecimal() and int(room) <= 2147483647
            )
        self.pending_visits.difference_update(self.visited_rooms)
        self.sent_visits.difference_update(self.visited_rooms)

    async def publish_room(self, room):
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
        # AP sends a batch of IDs without individual confirmation timestamps.
        for location in locations:
            if location in self.server_locations and location not in self.confirmed_checks:
                self.last_confirmed_check = location
                self.confirmed_checks.add(location)

    def on_package(self, cmd, args):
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
            self.gameplay.pickup = None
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
            self.history_ready = False
            self.history_length = 0
            if self.inventory_watcher:
                self.inventory_watcher.invalidate_sync()
                self.inventory_watcher.announced_deliveries.clear()
            self.history_probe = "momo4_history_" + uuid4().hex
            asyncio.create_task(self.probe_room_state(self.history_probe, self.munny))
        elif (cmd == "SetReply" and self.position_session is not None
              and args.get("position_session") == self.position_session):
            value = args.get("value")
            if args.get("key") == self.position_key:
                self.current_room = value if type(value) is int and value >= 0 else None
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
        if self.base_offset is None:
            return set()
        locations = {location - self.base_offset for location in self.server_locations}
        return managed_item_ids(self.world_settings, locations)

    def earned_items(self):
        if self.server and self.history_ready and self.base_offset is not None:
            return [entry.item - self.base_offset for entry in self.items_received]
        return None

    def readiness(self, connected, watcher):
        if not connected:
            return "Waiting for room. Connect to your Momodora slot."
        if not watcher or not watcher.bridge_connected:
            return "Bridge unavailable. Start Momodora and the memory bridge."
        if watcher.game_version == "Unsupported":
            return "Unsupported game version. Launch Momodora 1.07."
        if watcher.bridge_writable is False:
            return "Bridge is read-only. Restart it with --write."
        if watcher.game_version is None:
            return "Waiting for game. Launch Momodora 1.07."
        if not watcher.loaded_on_previous_poll:
            return "At the title screen. Load a save or start a new game."
        if not self.sync_inventory:
            return "Inventory sync paused. Use /inventory_sync on to resume."
        if not self.history_ready:
            return "Waiting for room items. Inventory sync will start automatically."
        if watcher.inventory_state == "Paused during dialogue":
            return "Close dialogue to resume inventory sync."
        if watcher.inventory_state not in {"In sync", "Sync blocked"}:
            return "Restoring inventory. Wait for sync to finish."
        return None

    def status_panel(self):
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
        lines = [connection]
        action = self.readiness(connected, watcher)
        if action:
            lines.append(action)

        if connected:
            enabled = self.server_locations
            confirmed = self.checked_locations & enabled
            pending = (gameplay.pending_checks & self.missing_locations) if same_scope else set()
            dialogue = set()
            if same_scope and self.sync_inventory:
                dialogue = (gameplay.shop_dialogue_checks & self.missing_locations) - pending
            checks = f"Checks {len(confirmed)}/{len(enabled)} confirmed · {len(pending)} awaiting server"
            if same_scope and gameplay.save_sync:
                unsaved = gameplay.unsaved_checks & self.missing_locations
                checks += f" · {len(unsaved)} waiting for a bell save"
            if dialogue:
                checks += f" · {len(dialogue)} shop purchase(s) waiting for dialogue to close"
            lines.append(checks)
            last = self.last_confirmed_check
            last_name = "—"
            if last is not None:
                last_name = LOCATION_NAMES.get(last - self.base_offset) or self.location_names.lookup_in_slot(last, self.slot)
            lines.append(f"Last confirmed check · {last_name}")

            final = self.base_offset + FINAL_BOSS_LOCATION
            queen = ("confirmed" if final in confirmed else
                     "defeat observed" if same_scope and gameplay.final_boss_seen else "pending")
            goal = self.world_settings.get("goal", 0)
            progress = f"Queen {queen}"
            if goal == 1:
                earned = self.earned_items()
                leaf = "waiting for item history"
                if earned is not None:
                    leaf = "received" if FRESH_SPRING_LEAF in earned else "pending"
                progress = f"Fresh Spring Leaf {leaf} · {progress}"
            elif goal == 2:
                remaining = len((enabled - confirmed) - {final})
                progress = f"{remaining} randomized checks remaining · {progress}"
            goal_name = {0: "Any%", 1: "True Ending", 2: "100%"}[goal]
            if same_scope and gameplay.goal_sent:
                progress += " · Completion reported"
            lines.append(f"{goal_name} goal · {progress}")

            mode = self.world_settings.get("deathlink", 0)
            mode_name = {0: "Off", 1: "Boss rooms", 2: "Always"}[mode]
            deathlink = f"DeathLink {mode_name}"
            threshold = self.world_settings.get("dl_amount", 1)
            if mode and threshold > 1:
                remaining = threshold - (gameplay.death_tally if same_scope else 0)
                deathlink += f" · {remaining} eligible local death(s) until next link"
            if mode and gameplay.linked_death:
                deathlink += f" · Incoming link waiting ({gameplay.linked_death})"
            lines.append(deathlink)

        build = watcher.bridge_build if watcher else None
        pid = watcher.process if watcher else None
        bridge = "connected" if watcher and watcher.bridge_connected else "unavailable"
        writable = watcher.bridge_writable if watcher else None
        writes = {True: "write enabled", False: "read-only", None: "write status unknown"}[writable]
        if watcher and watcher.loaded_on_previous_poll:
            save = "Save loaded"
        elif version == "1.07":
            save = "No save loaded"
        else:
            save = "Save unknown"
        inventory = watcher.inventory_state if connected and watcher else "Waiting for room"
        if connected and not self.sync_inventory:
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
        from kvui import GameManager  # Set up Archipelago's frozen Kivy environment first.

        from kivy.clock import Clock
        from kivy.metrics import dp
        from kivy.uix.boxlayout import BoxLayout
        from kivymd.uix.button import MDButton, MDButtonText
        from kivymd.uix.label import MDLabel

        class MomodoraManager(GameManager):
            base_title = "Archipelago Momodora RUtM Client"

            def build(self):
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
                    overview, diagnostic = self.ctx.status_panel()
                    summary.text = overview
                    if details.parent:
                        details.text = diagnostic

                def toggle_details(_button):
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
                refresh = getattr(self, "status_refresh", None)
                if refresh is not None:
                    refresh.cancel()
                super().on_stop()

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
        on_attach=context.toast_attached, munny_sync=lambda: context.munny,
        trim_guard=context.gameplay.trim_guard, temporary_items=context.gameplay.temporary_items,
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
        if context.progress_map is not None:
            await context.progress_map.close()
        await context.shutdown()


def run(*args):
    parser = get_base_parser(description="Momodora RUtM 1.07 Archipelago Client")
    parser.add_argument("--name", help="Slot name")
    asyncio.run(main(parser.parse_args(args)))
