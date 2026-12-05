"""Game-to-room events for the Momodora 1.07 bridge."""
import asyncio
from dataclasses import dataclass
from time import monotonic

from .game import BridgeError, open_game

BOSS_ROOMS = {53, 73, 141, 193, 153, 104, 97, 212, 232}
FINAL_BOSS_ROOM = 232
FINAL_BOSS_LOCATION = 83
FIRST_BELLFLOWER = 0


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

    @classmethod
    def parse(cls, payload):
        room, saves, deaths, health, cutscene, talking, live, saved, sources, spider = payload.split("|")
        return cls(int(room), float(saves), float(deaths), float(health), float(cutscene),
                   talking == "True", float(live), float(saved),
                   frozenset(int(source) for source in sources.split(",") if source), float(spider))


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
            return

        scope = (ctx.server_address, getattr(ctx, "server_seed_name", ctx.seed_name), ctx.team, ctx.slot)
        if scope != self.scope:
            self.reset_world(scope)
        await self.send_pending()
        async with open_game() as game:
            if await game.request("in-game") != "True":
                self.previous = None
                self.pickup = None
                self.suppress_death = False
                return
            sample = Snapshot.parse(await game.request("gameplay"))
            await self.bellflower(game, sample)
            await self.deaths(game, sample)
            await self.goal(sample)
            self.previous = sample
        await self.send_pending()

    async def bellflower(self, game, sample):
        ctx = self.ctx
        location = ctx.base_offset + FIRST_BELLFLOWER
        if sample.room != 25:
            self.pickup = None
            return
        if location not in ctx.missing_locations or location in self.pending_checks:
            return

        prior = self.previous
        if (prior and prior.room == sample.room and prior.saves == sample.saves and prior.deaths == sample.deaths
                and FIRST_BELLFLOWER not in prior.sources and FIRST_BELLFLOWER in sample.sources):
            self.pickup = prior

        placement = ctx.locations_info.get(location)
        if self.pickup is None or placement is None or sample.conversation:
            return
        belongs_here = ctx.slot_concerns_self(placement.player)
        keeps_bellflower = belongs_here and placement.item == ctx.base_offset + 4
        if not keeps_bellflower:
            result = await game.request(
                f"replace-bellflower {self.pickup.bellflower} {self.pickup.saved_bellflower}"
            )
            if result != "True":
                return
        self.pickup = None
        self.pending_checks.add(location)
        self.next_send = 0
        self.report("Detected Bellflower - Sacred Ordalia Grove. Sending its location check.")

    async def send_pending(self):
        ctx = self.ctx
        acknowledged = self.pending_checks & ctx.checked_locations
        if acknowledged:
            self.pending_checks.difference_update(acknowledged)
            self.report(f"Archipelago acknowledged {len(acknowledged)} location check(s).")
        now = monotonic()
        if self.pending_checks and now >= self.next_send:
            await ctx.send_msgs([{"cmd": "LocationChecks", "locations": sorted(self.pending_checks)}])
            self.next_send = now + 2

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
