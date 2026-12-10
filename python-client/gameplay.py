"""The Launcher polls the Memory Bridge for live observations and translates them into Archipelago actions. The watcher owns temporary checks, pending reports, native shop and pickup presentation, DeathLink, and goal detection. Inventory writes for delivered rewards are coordinated separately in inventory.py."""
import asyncio
from base64 import b64encode
from time import monotonic

from BaseClasses import ItemClassification

try:
    from .bridge import BridgeError
except ImportError:
    from bridge import BridgeError
try:
    from .game_snapshot import Snapshot
except ImportError:
    from game_snapshot import Snapshot
from .Locations import get_all_locations

BOSS_ROOMS = {53, 73, 141, 193, 153, 104, 97, 212, 232}
FINAL_BOSS_ROOM = 232
FINAL_BOSS_LOCATION = 83
FRESH_SPRING_LEAF = 43
FRESH_SPRING_LEAF_LOCATION = 28
CINDER_KEY_ITEM = 49
CINDER_KEY_LOCATION = 5
SOFT_TISSUE_ITEM = 36
SOFT_TISSUE_LOCATION = 27
LOCATION_NAMES = {location.code: name for name, location in get_all_locations().items()}
SHOP_TOKENS = (19, 20, 29, 30)
SHOP_TITLE_BYTES = 47
SHOP_DESCRIPTION_BYTES = 239
ITEM_CLASSIFICATIONS = (
    (ItemClassification.progression, "Progression"),
    (ItemClassification.useful, "Useful"),
    (ItemClassification.trap, "Trap"),
)


def native_text(line, limit):
    """Fit text into the game's byte limits without cutting a UTF-8 character."""
    text = " ".join(line.replace("\0", "").split())
    return text.encode("utf-8")[:limit].decode("utf-8", errors="ignore").encode("utf-8")


class Gameplay:
    def __init__(self, context, report):
        """Keep per-slot queues separate from state tied to the current game process."""
        self.ctx = context
        self.report = report
        self.scope = None
        self.previous = None
        self.pending_checks = set()
        self.temporary_checks = set()
        self.saved_reward_checks = set()
        self.next_send = 0
        self.death_tally = 0
        self.linked_death = None
        self.suppress_death = False
        self.final_boss_seen = False
        self.goal_sent = False
        self.meow_sent = False
        self.last_error = None
        self.pickup_labels_dirty = False
        self.pickup_label_room = None
        self.pickup_label_sources = set()
        self.pickup_label_sources_room = None
        self.pickup_label_error = None
        self.shop_room = None
        self.shop_stock = {}
        self.shop_process = None
        self.shop_ready = False
        self.shop_needs_reset = False
        self.shop_held = set()
        self.shop_dialogue_checks = set()

    def reset_world(self, scope):
        """Drop evidence and pending work when the Archipelago slot changes."""
        self.scope = scope
        self.shop_room = None
        self.shop_ready = False
        self.shop_dialogue_checks.clear()
        self.previous = None
        self.pending_checks.clear()
        self.temporary_checks.clear()
        self.saved_reward_checks.clear()
        self.next_send = 0
        self.death_tally = 0
        self.suppress_death = False
        self.final_boss_seen = False
        self.goal_sent = False
        self.meow_sent = False
        self.pickup_label_room = None
        self.pickup_label_sources.clear()
        self.pickup_label_sources_room = None
        self.pickup_label_error = None

    async def run(self):
        """Poll until shutdown and attempt to restore native shop stock before exiting."""
        while True:
            try:
                await self.poll()
                self.last_error = None
            except (BridgeError, OSError, ValueError, asyncio.TimeoutError) as error:
                if str(error) != self.last_error:
                    self.report(f"Gameplay bridge waiting: {error or type(error).__name__}")
                    self.last_error = str(error)
                if not self.save_sync:
                    self.previous = None
                self.shop_dialogue_checks.clear()
                await self.ctx.publish_room(None)
            interval = 0.1 if self.shop_stock else 0.2
            await asyncio.sleep(interval if self.ctx.slot is not None and self.ctx.base_offset is not None else 1)

    @property
    def save_sync(self):
        """Read the generation option from the authenticated slot's settings."""
        return bool(self.ctx.world_settings.get("save_sync"))

    def trim_guard(self):
        """Tie inventory writes to the last live observation so a rollback invalidates them."""
        if not self.save_sync:
            return ""
        sample = self.previous
        if self.scope != self.ctx.room_scope() or not sample or sample.health <= 0:
            return None
        sources = ",".join(map(str, sorted(sample.sources)))
        return f"{sample.process}|{sample.saves:.16g}|{sample.deaths:.16g}|{sources}"

    def temporary_items(self):
        """Keep local scout rewards available until matching item history can supply them."""
        ctx = self.ctx
        if not self.save_sync or self.scope != ctx.room_scope():
            return ()
        # Match the source location as well as the item ID. A copy delivered
        # from a different check cannot replace this saved local reward.
        delivered = {(entry.location, entry.item) for entry in ctx.items_received if entry.player == ctx.slot}
        items = []
        resolved = set()
        for location in self.temporary_checks | self.saved_reward_checks:
            placement = ctx.locations_info.get(location)
            if placement is None:
                continue
            if not ctx.slot_concerns_self(placement.player) or (location, placement.item) in delivered:
                resolved.add(location)
            else:
                items.append(placement.item - ctx.base_offset)
        self.saved_reward_checks.difference_update(resolved)
        return items

    def discard_unsaved(self):
        """Clear Temporary Checks after the game rolls back to a save."""
        if self.temporary_checks:
            self.report(f"Lost {len(self.temporary_checks)} temporary check(s).")
            self.temporary_checks.clear()

    def bank_checks(self):
        """Move bell-saved checks into the send queue while retaining their local rewards."""
        if self.temporary_checks:
            self.pending_checks.update(self.temporary_checks)
            self.saved_reward_checks.update(self.temporary_checks)
            self.report(f"Saved {len(self.temporary_checks)} location check(s). Sending to Archipelago.")
            self.temporary_checks.clear()
            self.next_send = 0

    async def poll(self):
        """Process one observation and classify it as a bell save, rollback, or ordinary play before updating checks."""
        ctx = self.ctx
        if not ctx.gameplay_sync.enabled:
            return
        if ctx.slot is None or not ctx.server or ctx.base_offset is None:
            if not self.save_sync:
                self.previous = None
            self.shop_dialogue_checks.clear()
            if self.pickup_labels_dirty:
                async with self.ctx.gameplay_sync.open_game() as game:
                    await self.update_pickup_labels(game)
            if self.shop_stock and not self.save_sync:
                await self.restore_shop()
            return

        scope = ctx.room_scope()
        if scope != self.scope:
            if self.shop_stock:
                await self.restore_shop()
                if self.shop_stock:
                    return
            self.reset_world(scope)
        await self.send_pending()
        munny = ctx.munny if self.save_sync else None
        if munny:
            await munny.flush_saved_balance()
        async with self.ctx.gameplay_sync.open_game() as game:
            if await game.request("in-game") != "True":
                if ctx.room_scope() == scope:
                    await ctx.publish_room(None)
                self.previous = None
                self.discard_unsaved()
                if munny:
                    munny.save_loaded = False
                self.suppress_death = False
                self.shop_dialogue_checks.clear()
                # The game's stock can survive the title screen even if its text
                # and inventory are rebuilt. Keep the original stock for cleanup.
                self.shop_needs_reset = True
                return
            sample = Snapshot.parse(await game.request("gameplay save-sync" if munny else "gameplay"))
            prior = self.previous
            if ctx.room_scope() == scope:
                await ctx.publish_room(sample.room if sample.room >= 0 else None)
            saved_at_bell = (
                prior is not None and sample.process == prior.process and sample.health > 0
                and sample.saves > prior.saves and sample.deaths <= prior.deaths
            )
            # A bell save can reset the live death counter in the same sample.
            rollback = self.save_sync and (sample.health <= 0 or (prior is not None and not saved_at_bell and (
                sample.process != prior.process or sample.deaths != prior.deaths or sample.saves < prior.saves
            )))
            if munny:
                if rollback:
                    munny.save_loaded = False
                elif ctx.inventory_watcher and ctx.inventory_watcher.bridge_writable is True:
                    await munny.observe_save(game, sample, saved_at_bell)
            if not rollback and sample.health > 0:
                await self.update_pickup_labels(game, sample)
            elif self.pickup_labels_dirty:
                await self.update_pickup_labels(game)
            if rollback:
                self.discard_unsaved()
                self.shop_needs_reset = True
            else:
                self.field_checks(sample)
                await self.soft_tissue_check(game, sample)
                await self.shop_checks(game, sample)
            # Include any newly detected pickup or purchase from this same sample.
            if self.save_sync and saved_at_bell:
                self.bank_checks()
            await self.transformation(sample)
            await self.deaths(game, sample)
            await self.goal(sample)
            self.previous = sample
        if munny:
            await munny.flush_saved_balance()
        await self.send_pending()

    async def transformation(self, sample):
        """Announce the first observed form change in this slot."""
        prior = self.previous
        if (self.meow_sent or prior is None or prior.player_form is None or
                sample.player_form is None or prior.player_form == sample.player_form or
                sample.deaths != prior.deaths or sample.saves < prior.saves):
            return
        message = "Meow :3"
        await self.ctx.send_msgs([{"cmd": "Say", "text": message}])
        self.meow_sent = True
        self.ctx.show_toast(message)

    # Convert observed game events into acknowledged Archipelago checks.
    def queue_check(self, source):
        """Translate a game source into a location and stage it according to Save Sync."""
        ctx = self.ctx
        location = ctx.base_offset + source
        if source not in LOCATION_NAMES or location not in ctx.missing_locations or self.has_queued_check(location):
            return
        if self.save_sync:
            self.temporary_checks.add(location)
            self.report(f"Detected {LOCATION_NAMES[source]}. Save at a bell to send its location check.")
        else:
            self.pending_checks.add(location)
            self.next_send = 0
            self.report(f"Detected {LOCATION_NAMES[source]}. Sending its location check.")

    def has_queued_check(self, location):
        """Treat both unsaved and pending checks as observed to avoid duplicate detection."""
        return location in self.pending_checks or location in self.temporary_checks

    def field_checks(self, sample):
        """Recognize field pickups from their flags and the rooms where those flags are meaningful."""
        # The bridge never sets this flag when granting Soft Tissue. A pickup
        # made while sync was paused can be reported upon returning to its room.
        if SOFT_TISSUE_LOCATION in sample.room_sources and SOFT_TISSUE_LOCATION in sample.sources:
            self.queue_check(SOFT_TISSUE_LOCATION)

        # These grants can set the pickup flag before the player visits its room.
        for source, item in ((FRESH_SPRING_LEAF_LOCATION, FRESH_SPRING_LEAF),
                             (CINDER_KEY_LOCATION, CINDER_KEY_ITEM)):
            if (source in sample.room_sources and source in sample.sources and
                    self.ctx.base_offset + source in self.ctx.missing_locations and
                    item in (self.ctx.earned_items() or ())):
                self.queue_check(source)

        prior = self.previous
        if not prior or sample.saves < prior.saves or sample.deaths != prior.deaths:
            return
        newly_set = (sample.sources - prior.sources) & (sample.room_sources | prior.room_sources)
        for source in sorted(newly_set):
            pickup_room = sample.room if source in sample.room_sources else prior.room
            self.fallback_pickup_toast(source, pickup_room)
            self.queue_check(source)

    def fallback_pickup_toast(self, source, room):
        """Show the scouted reward if the Memory Bridge did not apply its native label."""
        if self.pickup_label_sources_room == room and source in self.pickup_label_sources:
            return
        location = self.ctx.base_offset + source
        if location in self.ctx.checked_locations:
            text = "Location Already Checked"
        elif location in self.ctx.missing_locations:
            placement = self.placement_label(source)
            text = f"Got {placement[1]}" if placement else f"Picked up {LOCATION_NAMES.get(source, 'an item')}"
        else:
            return
        self.ctx.show_toast(text)

    async def soft_tissue_check(self, game, sample):
        """Recover a check when an early delivered Soft Tissue suppressed the normal pickup."""
        ctx = self.ctx
        source = SOFT_TISSUE_LOCATION
        location = ctx.base_offset + source
        if (source not in sample.room_sources or location not in ctx.missing_locations or
                self.has_queued_check(location) or SOFT_TISSUE_ITEM not in (ctx.earned_items() or ())):
            return

        # An early grant suppresses the vanilla pickup while the item is held.
        for command in ("inventory", "equipment"):
            items = await game.request(command)
            if any(int(float(item)) == SOFT_TISSUE_ITEM for item in items.split(",") if item):
                if (int(await game.request("room")) == sample.room and
                        ctx.room_scope() == self.scope):
                    self.queue_check(source)
                return

    async def pause(self, connect):
        """Drop observations and restore native overrides before vanilla play.

        Keep confirmed and pending check history. Temporary Checks belong to
        the save we were polling and cannot carry over to a vanilla session.
        """
        self.previous = None
        self.discard_unsaved()
        self.linked_death = None
        self.suppress_death = False
        self.shop_dialogue_checks.clear()
        if not self.shop_stock and not self.pickup_labels_dirty:
            return
        async with connect() as game:
            await self.update_pickup_labels(game)
            if self.shop_stock:
                await self.release_stock(game)
        if self.shop_stock or self.pickup_labels_dirty:
            raise BridgeError("The game did not restore all overrides. Close menus or restart Momodora.")

    async def restore_shop(self):
        """Open a bridge session to release the watcher's native shop overrides."""
        async with self.ctx.gameplay_sync.open_game() as game:
            if await game.request("in-game") != "True":
                self.shop_needs_reset = True
            elif await game.request("conversation") != "True":
                await self.release_stock(game)

    async def release_stock(self, game):
        """Remove leftover tokens and restore the stock values captured before the overrides."""
        # The stock snapshots belong to one process. After a restart, do
        # not clear token IDs from a newly loaded game's inventory.
        if self.shop_stock and (self.shop_process is None or
                                await game.request("pid") == str(self.shop_process)):
            for source, (original, token, _, _) in self.shop_stock.items():
                if await game.request(f"shop-set {source} {token} {original}") != "True":
                    return
            tokens = ",".join(str(token) for _, token, _, _ in self.shop_stock.values())
            await game.request("shop-clear " + tokens)
        self.shop_stock.clear()
        self.shop_process = None
        self.shop_held.clear()
        self.shop_room = None
        self.shop_ready = False
        self.shop_needs_reset = False

    def shop_sold_out(self, location):
        """Hide purchases already observed locally while confirmation is outstanding."""
        return location in self.ctx.checked_locations or self.has_queued_check(location)

    def placement_label(self, source):
        """Resolve scout data through the recipient's item catalog for display in game."""
        ctx = self.ctx
        placement = ctx.locations_info.get(ctx.base_offset + source)
        if placement is None:
            return None
        classification = next(
            (label for flag, label in ITEM_CLASSIFICATIONS if placement.flags & flag),
            "Filler",
        )
        item = ctx.item_names.lookup_in_slot(placement.item, placement.player) or "Archipelago Item"
        if placement.player != ctx.slot:
            recipient = ctx.player_names.get(placement.player, f"Player {placement.player}")
            item = f"{item} for {recipient}"
        return classification, f"({classification}) {item}"

    async def update_pickup_labels(self, game, sample=None):
        """Refresh the native pickup overrides and record which sources the bridge actually patched."""
        if sample is not None and sample.conversation:
            return
        entries = []
        waiting_for_scout = False
        if sample is not None:
            for source in sorted(sample.room_sources - sample.sources):
                location = self.ctx.base_offset + source
                if location in self.ctx.checked_locations:
                    text, icon = "Location Already Checked", -1
                elif location in self.ctx.missing_locations:
                    placement = self.placement_label(source)
                    if placement is None:
                        waiting_for_scout = True
                        continue
                    _, label = placement
                    text = f"Got {label}"
                    reward = self.ctx.locations_info[location]
                    icon = reward.item - self.ctx.base_offset if reward.player == self.ctx.slot else -1
                else:
                    continue
                encoded = b64encode(native_text(text, SHOP_DESCRIPTION_BYTES)).decode("ascii")
                entries.append(f"{source}:{icon}:{encoded}")
        if waiting_for_scout and self.pickup_label_error != "Waiting for Archipelago scout data.":
            self.report("Native pickup text waiting for Archipelago scout data.")
            self.pickup_label_error = "Waiting for Archipelago scout data."
        elif not waiting_for_scout and not entries:
            self.pickup_label_error = None
        room = sample.room if sample is not None else -1
        if not entries and (not self.pickup_labels_dirty or
                            (sample is not None and self.pickup_label_room == room)):
            return
        # A lost reply can hide an applied patch. Keep cleanup armed until the
        # bridge confirms the empty override request.
        if entries:
            self.pickup_labels_dirty = True
        try:
            response = await game.request(" ".join(["pickup-labels", str(room), *entries]))
        except BridgeError as error:
            if str(error) != self.pickup_label_error:
                self.report(f"Native pickup text waiting: {error}")
                self.pickup_label_error = str(error)
        else:
            status, separator, source_text = response.partition("|")
            if not separator or status not in ("True", "False"):
                raise BridgeError("The memory bridge returned an invalid pickup-label response.")
            try:
                applied_sources = {int(source) for source in source_text.split(",") if source}
            except ValueError as error:
                raise BridgeError("The memory bridge returned invalid pickup source IDs.") from error
            if self.pickup_label_sources_room != room:
                self.pickup_label_sources.clear()
                self.pickup_label_sources_room = room
            self.pickup_label_sources.update(applied_sources)
            if status == "True":
                self.pickup_label_error = None
                self.pickup_label_room = room if entries else None
                if not entries:
                    self.pickup_labels_dirty = False
                    self.pickup_label_sources.clear()
                    self.pickup_label_sources_room = None
            else:
                message = "Native pickup text deferred by the memory bridge."
                if message != self.pickup_label_error:
                    self.report(message)
                    self.pickup_label_error = message

    def shop_label(self, source):
        """Encode the shop title and purchase prompt within the bridge's byte limits."""
        title = "Archipelago Item"
        description = "Use /shop in Archipelago."
        placement = self.placement_label(source)
        if placement:
            classification, label = placement
            title = f"({classification[0]}) {title}"
            description = f"Purchase: {label}"

        # Base64 keeps both lines in one ASCII bridge argument.
        first_page = native_text(title, SHOP_TITLE_BYTES)
        second_page = native_text(description, SHOP_DESCRIPTION_BYTES)
        return b64encode(first_page + b"\0" + second_page).decode("ascii")

    async def shop_checks(self, game, sample):
        """Manage room stock and translate tokens found after dialogue into purchase checks."""
        self.shop_dialogue_checks.clear()
        if sample.conversation and sample.room == self.shop_room and not self.shop_needs_reset:
            sold = {source: token for source, (_, token, _, sold) in self.shop_stock.items() if sold}
            if sold:
                # Track before writing so a lost reply still gets cleaned up.
                self.shop_held.update(sold.values())
                entries = ",".join(f"{source}:{token}" for source, token in sold.items())
                await game.request("shop-hold " + entries)
        elif not sample.conversation and self.shop_held:
            tokens = ",".join(map(str, sorted(self.shop_held)))
            await game.request("shop-clear " + tokens)
            self.shop_held.clear()

        if sample.room == self.shop_room:
            for source, (_, token, description, _) in self.shop_stock.items():
                if await game.request(f"shop-label {source} {token} {description}") != "True":
                    self.shop_needs_reset = True
        active = {token: source for source, (_, token, _, sold) in self.shop_stock.items() if not sold}
        if sample.conversation:
            if active and sample.room == self.shop_room and not self.shop_needs_reset:
                # Observe purchase tokens without consuming them before dialogue closes.
                try:
                    inventory = await game.request("inventory")
                    equipment = await game.request("equipment")
                    tokens = {float(entry) for entry in (inventory + "," + equipment).split(",") if entry}
                    self.shop_dialogue_checks.update(self.ctx.base_offset + active[token]
                                                     for token in active.keys() & tokens)
                except (BridgeError, ValueError):
                    pass
            return

        if active and not self.shop_needs_reset:
            entries = await game.request("shop-receipts " + ",".join(map(str, active)))
            for receipt in filter(None, entries.split(",")):
                self.queue_check(active[int(receipt)])

        if self.shop_needs_reset or sample.room != self.shop_room:
            await self.release_stock(game)
            if self.shop_stock:
                return
            self.shop_room = sample.room

        for source, (original, token, description, _) in list(self.shop_stock.items()):
            updated = self.shop_label(source)
            sold_out = self.shop_sold_out(self.ctx.base_offset + source)
            if updated != description:
                if await game.request(f"shop-set {source} {token} {token} {updated}") != "True":
                    updated = description
            self.shop_stock[source] = (original, token, updated, sold_out)

        if self.shop_ready:
            return

        stock = await game.request("shop-stock")
        ready = True
        for entry, token in zip(filter(None, stock.split(",")), SHOP_TOKENS):
            source, original = entry.split(":")
            source = int(source)
            location = self.ctx.base_offset + source
            sold_out = self.shop_sold_out(location)
            if source in self.shop_stock or (location not in self.ctx.missing_locations and not sold_out):
                continue
            if float(original) in SHOP_TOKENS:
                continue
            description = self.shop_label(source)
            # Record the prior stock before sending. A lost reply can leave a
            # token installed, so give the next poll or pause enough to undo it.
            self.shop_process = sample.process
            self.shop_stock[source] = (original, token, description, sold_out)
            try:
                applied = await game.request(f"shop-set {source} {original} {token} {description}")
            except (BridgeError, OSError, asyncio.TimeoutError):
                self.shop_needs_reset = True
                raise
            if applied != "True":
                del self.shop_stock[source]
                ready = False
        self.shop_ready = ready

    async def send_pending(self):
        """Retry pending checks until the room confirms them in its checked locations."""
        ctx = self.ctx
        acknowledged = self.pending_checks & ctx.checked_locations
        if acknowledged:
            self.pending_checks.difference_update(acknowledged)
            self.report(f"Archipelago acknowledged {len(acknowledged)} location check(s).")
            for location in sorted(acknowledged):
                ctx.toast_location(location)
        now = monotonic()
        if self.pending_checks and now >= self.next_send:
            await ctx.send_msgs([{"cmd": "LocationChecks", "locations": sorted(self.pending_checks)}])
            self.next_send = now + 2

    # Apply room rules that affect death handling and completion.
    async def deaths(self, game, sample):
        """Apply DeathLink and Fast Kill while preventing an injected death from being echoed."""
        ctx = self.ctx
        settings = ctx.world_settings
        prior = self.previous
        deathlink = settings.get("deathlink", 0)
        fast_kill = settings.get("fast_kill", 0)
        died = prior is not None and sample.deaths > prior.deaths
        if died:
            if self.suppress_death:
                self.suppress_death = False
            elif deathlink == 2 or (deathlink == 1 and (prior.room in BOSS_ROOMS or sample.room in BOSS_ROOMS)):
                self.death_tally += int(sample.deaths - prior.deaths)
                if self.death_tally >= max(1, settings.get("dl_amount", 1)):
                    self.death_tally = 0
                    await ctx.send_death(f"{ctx.player_names[ctx.slot]} died in Momodora.")
        if sample.conversation or sample.health <= 0:
            return
        if self.linked_death:
            if deathlink == 1 and sample.room not in BOSS_ROOMS:
                self.linked_death = None
            elif deathlink:
                await game.request(f"kill {sample.room}")
                self.suppress_death = True
                self.report(f"Applied DeathLink from {self.linked_death}.")
                self.linked_death = None
                return
        if prior and sample.room == prior.room and sample.spider > prior.spider:
            await game.request(f"kill {sample.room}")
            self.report("Applied the spider merchant anti-softlock death.")
            return
        fast = fast_kill == 2 or (fast_kill == 1 and sample.room in BOSS_ROOMS)
        if fast and prior and sample.room == prior.room and sample.deaths == prior.deaths and sample.health < prior.health:
            await game.request(f"kill {sample.room}")

    async def goal(self, sample):
        """Report completion after the final boss, configured goal, and server confirmation agree."""
        ctx = self.ctx
        if sample.room == FINAL_BOSS_ROOM and sample.cutscene == 1000:
            self.final_boss_seen = True
        if not self.final_boss_seen or self.goal_sent:
            return
        location = ctx.base_offset + FINAL_BOSS_LOCATION
        goal = ctx.world_settings.get("goal", 0)
        if goal == 1 and FRESH_SPRING_LEAF not in (ctx.earned_items() or ()):
            return
        if goal == 2 and ctx.missing_locations - {location}:
            return
        if location in ctx.missing_locations and location not in self.pending_checks:
            self.pending_checks.add(location)
            self.next_send = 0
            return
        if location in ctx.checked_locations:
            await ctx.send_msgs([{"cmd": "StatusUpdate", "status": 30}])
            self.goal_sent = True
            self.report("Momodora goal complete.")
