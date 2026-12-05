"""Game-to-room events for the Momodora 1.07 bridge."""
import asyncio
from dataclasses import dataclass
from time import monotonic

from .game import BridgeError, open_game
from .Locations import get_all_locations

BOSS_ROOMS = {53, 73, 141, 193, 153, 104, 97, 212, 232}
FINAL_BOSS_ROOM = 232
FINAL_BOSS_LOCATION = 83
FIRST_BELLFLOWER = 0
LOCATION_NAMES = {location.code: name for name, location in get_all_locations().items()}
SHOP_TOKENS = (19, 20, 29, 30)


# The compact bridge payload is the input contract for gameplay decisions.
@dataclass(frozen=True)
class Snapshot:
    room: int
    saves: float
    deaths: float
    health: float
    cutscene: float
    conversation: bool
    bellflower: float
    saved_bellflower: float
    sources: frozenset[int]
    spider: float
    room_sources: frozenset[int]

    @classmethod
    def parse(cls, payload):
        room, saves, deaths, health, cutscene, talking, live, saved, sources, spider, room_sources = payload.split("|")
        return cls(int(room), float(saves), float(deaths), float(health), float(cutscene),
                   talking == "True", float(live), float(saved),
                   frozenset(int(source) for source in sources.split(",") if source), float(spider),
                   frozenset(int(source) for source in room_sources.split(",") if source))


class Gameplay:
    def __init__(self, context, report):
        self.ctx = context
        self.report = report
        self.scope = None
        self.previous = None
        self.pickup = None
        self.pending_checks = set()
        self.next_send = 0
        self.death_tally = 0
        self.linked_death = None
        self.suppress_death = False
        self.final_boss_seen = False
        self.goal_sent = False
        self.last_error = None
        self.shop_room = None
        self.shop_stock = {}

    def reset_world(self, scope):
        self.scope = scope
        self.previous = None
        self.pickup = None
        self.pending_checks.clear()
        self.next_send = 0
        self.death_tally = 0
        self.linked_death = None
        self.suppress_death = False
        self.final_boss_seen = False
        self.goal_sent = False

    async def run(self):
        while True:
            try:
                await self.poll()
                self.last_error = None
            except (BridgeError, OSError, ValueError, asyncio.TimeoutError) as error:
                if str(error) != self.last_error:
                    self.report(f"Gameplay bridge waiting: {error or type(error).__name__}")
                    self.last_error = str(error)
                self.previous = None
            await asyncio.sleep(0.2 if self.ctx.gameplay_enabled else 1)

    async def poll(self):
        ctx = self.ctx
        if not ctx.gameplay_enabled or ctx.slot is None or not ctx.server or ctx.base_offset is None:
            self.previous = None
            self.pickup = None
            if self.shop_stock:
                await self.restore_shop()
            return

        scope = (ctx.server_address, getattr(ctx, "server_seed_name", ctx.seed_name), ctx.team, ctx.slot)
        if scope != self.scope:
            if self.shop_stock:
                await self.restore_shop()
                if self.shop_stock:
                    return
            self.reset_world(scope)
        await self.send_pending()
        async with open_game() as game:
            if await game.request("in-game") != "True":
                self.previous = None
                self.pickup = None
                self.suppress_death = False
                self.shop_stock.clear()
                self.shop_room = None
                return
            sample = Snapshot.parse(await game.request("gameplay"))
            if ctx.sync_inventory:
                self.field_checks(sample)
                await self.shop_checks(game, sample)
            else:
                await self.bellflower(game, sample)
                if self.shop_stock and not sample.conversation:
                    await self.release_stock(game)
            await self.deaths(game, sample)
            await self.goal(sample)
            self.previous = sample
        await self.send_pending()

    # Convert observed game events into acknowledged Archipelago checks.
    def queue_check(self, source):
        ctx = self.ctx
        location = ctx.base_offset + source
        if source in LOCATION_NAMES and location in ctx.missing_locations and location not in self.pending_checks:
            self.pending_checks.add(location)
            self.next_send = 0
            self.report(f"Detected {LOCATION_NAMES[source]}. Sending its location check.")

    def field_checks(self, sample):
        prior = self.previous
        if not prior or sample.saves < prior.saves or sample.deaths != prior.deaths:
            return
        newly_set = (sample.sources - prior.sources) & (sample.room_sources | prior.room_sources)
        for source in sorted(newly_set):
            self.queue_check(source)

    async def restore_shop(self):
        async with open_game() as game:
            if await game.request("in-game") != "True":
                self.shop_stock.clear()
                self.shop_room = None
            elif await game.request("conversation") != "True":
                await self.release_stock(game)

    async def release_stock(self, game):
        for source, (original, token) in list(self.shop_stock.items()):
            await game.request(f"shop-set {source} {token} {original}")
            self.shop_stock.pop(source)
        self.shop_room = None

    async def shop_checks(self, game, sample):
        if sample.conversation:
            return

        if self.shop_stock:
            entries = await game.request("shop-receipts " + ",".join(str(token) for _, token in self.shop_stock.values()))
            receipts = {int(token) for token in entries.split(",") if token}
            for source, (original, token) in list(self.shop_stock.items()):
                if token in receipts:
                    self.queue_check(source)
                    await game.request(f"shop-set {source} {token} {original}")
                    self.shop_stock.pop(source)
            if sample.room != self.shop_room:
                await self.release_stock(game)

        if sample.room == self.shop_room:
            return
        stock = await game.request("shop-stock")
        for entry, token in zip(filter(None, stock.split(",")), SHOP_TOKENS):
            source, original = entry.split(":")
            source = int(source)
            location = self.ctx.base_offset + source
            if (location not in self.ctx.missing_locations or location in self.pending_checks
                    or source in self.shop_stock):
                continue
            if await game.request(f"shop-set {source} {original} {token}") == "True":
                self.shop_stock[source] = (original, token)
        self.shop_room = sample.room

    async def bellflower(self, game, sample):
        ctx = self.ctx
        location = ctx.base_offset + FIRST_BELLFLOWER
        if sample.room != 25:
            self.pickup = None
            return
        received_check = location in ctx.checked_locations or location in self.pending_checks
        if location not in ctx.missing_locations and not received_check:
            return

        prior = self.previous
        if (prior and prior.room == sample.room and prior.saves == sample.saves and prior.deaths == sample.deaths
                and FIRST_BELLFLOWER not in prior.sources and FIRST_BELLFLOWER in sample.sources):
            self.pickup = prior

        placement = ctx.locations_info.get(location)
        if self.pickup is None or placement is None or sample.conversation:
            return
        belongs_here = ctx.slot_concerns_self(placement.player)
        keeps_bellflower = not received_check and belongs_here and placement.item == ctx.base_offset + 4
        if not keeps_bellflower:
            result = await game.request(
                f"replace-bellflower {self.pickup.bellflower} {self.pickup.saved_bellflower}"
            )
            if result != "True":
                return
        self.pickup = None
        if received_check:
            self.report("Removed the vanilla Bellflower from an already checked location.")
            return
        self.pending_checks.add(location)
        self.next_send = 0
        self.report("Detected Bellflower - Sacred Ordalia Grove. Sending its location check.")

    async def send_pending(self):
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
        ctx = self.ctx
        if sample.room == FINAL_BOSS_ROOM and sample.cutscene == 1000:
            self.final_boss_seen = True
        if not self.final_boss_seen or self.goal_sent:
            return
        location = ctx.base_offset + FINAL_BOSS_LOCATION
        goal = ctx.world_settings.get("goal", 0)
        if goal == 1 and 43 not in (ctx.earned_items() or ()):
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
