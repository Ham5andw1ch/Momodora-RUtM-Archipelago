"""Local TCP connection to the Momodora memory bridge."""
import asyncio
from collections import Counter
from contextlib import asynccontextmanager
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import time
from uuid import uuid4

HOST = "127.0.0.1"
PORT = 43807
GAME = "Momodora 4 - Reverie Under the Moonlight"
FINAL_BOSS_CLEAR = 55
POOL_ITEMS = frozenset(range(1, FINAL_BOSS_CLEAR)) - {1, 3, 12, 16, 19, 20, 22, 28, 29, 30, 32, 33, 42, 45}


def managed_item_ids(settings, locations):
    """Mirror the Momodora APWorld's pool exclusions for existing rooms."""
    items = set(POOL_ITEMS)
    if not settings.get("hard_mode", bool(locations & set(range(31, 39)))):
        items.difference_update({6, 23, 26, 38, 40, 41, 44})
    if not settings.get("bugs", bool(locations & set(range(56, 76)))):
        items.difference_update({25, 34, 39})
    if not settings.get("vitality", bool(locations & set(range(39, 56)))):
        items.discard(54)
    return items
def inventory_log():
    directory = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "momodora"
    path = directory / "inventory-client.log"
    logger = logging.getLogger("momodora.inventory")
    if not logger.handlers:
        directory.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(path, maxBytes=1024 * 1024, backupCount=1, encoding="utf-8")
        formatter = logging.Formatter("%(asctime)sZ %(message)s", "%Y-%m-%dT%H:%M:%S")
        formatter.converter = time.gmtime
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return path, logger.info


# Bridge protocol and request helpers.
class BridgeError(RuntimeError):
    pass


class MemoryHost:
    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer

    async def read_reply(self):
        line = await asyncio.wait_for(self.reader.readline(), timeout=2)
        status, _, value = line.decode("utf-8", errors="replace").rstrip("\r\n").partition("\t")
        if status != "ok":
            raise BridgeError(value or "The Momodora memory bridge disconnected.")
        return value

    async def request(self, command):
        self.writer.write((command + "\n").encode("ascii"))
        await asyncio.wait_for(self.writer.drain(), timeout=2)
        return await self.read_reply()


@asynccontextmanager
async def open_game():
    reader, writer = await asyncio.wait_for(asyncio.open_connection(HOST, PORT), timeout=2)
    try:
        game = MemoryHost(reader, writer)
        if await game.read_reply() != "momodora-memory/1":
            raise BridgeError("Unsupported Momodora memory bridge protocol.")
        yield game
    finally:
        writer.close()
        await writer.wait_closed()


async def game_status(item_name=str):
    async with open_game() as game:
        if await game.request("in-game") != "True":
            return "Attached to 1.07. Load a save to inspect inventory."
        inventory = await game.request("inventory")
        items = ", ".join(item_name(int(float(item))) for item in inventory.split(",") if item)
        equipment = await game.request("equipment")
        equipped = ", ".join(item_name(int(float(item))) for item in equipment.split(",") if float(item) >= 0)
        room = await game.request("room")
        saves = await game.request("saves")
        deaths = await game.request("deaths")
        return (f"Room {room} | saves {saves} | deaths {deaths} | inventory {items or 'empty'}"
                f" | equipped {equipped or 'empty'}")


def item_totals(earned_items):
    return Counter(item for item in earned_items if 0 < item < FINAL_BOSS_CLEAR)


async def reconcile_inventory(game, counts):
    for item, quantity in counts.items():
        try:
            changed = await game.request(f"reconcile {item} {quantity}")
        except BridgeError as error:
            yield item, str(error)
        else:
            if changed == "True":
                yield item, None


# Periodic inventory observation and history-gated reconciliation.
class GameWatcher:
    def __init__(self, earned_items, report, can_restore, item_name=str, audit=None, managed_items=None,
                 on_restore=None):
        self.earned_items = earned_items
        self.managed_items = managed_items or (lambda: ())
        self.report = report
        self.can_restore = can_restore
        self.item_name = item_name
        self.last_message = None
        self.process = None
        self.failures = {}
        self.audit = audit
        self.last_inventory = None
        self.last_decision = None
        self.loaded_on_previous_poll = False
        self.last_trim_error = None
        self.on_restore = on_restore
        self.announced_deliveries = set()

    def note_deliveries(self, items):
        if self.loaded_on_previous_poll and self.can_restore():
            self.announced_deliveries.update(items)

    def reset_inventory_tracking(self):
        self.loaded_on_previous_poll = False
        self.announced_deliveries.clear()

    async def observe(self, game, trace, stage):
        if not self.audit:
            return
        try:
            snapshot = await game.request(f"observe {trace}")
        except BridgeError as error:
            snapshot = f"unavailable ({error})"
        if snapshot != self.last_inventory:
            self.audit(f"trace={trace} {stage} {snapshot}")
            self.last_inventory = snapshot

    def status(self, message):
        if message != self.last_message:
            self.last_message = message
            self.report(message)

    async def poll(self):
        trace = uuid4().hex[:12] if self.audit else None
        try:
            async with open_game() as game:
                pid = await game.request("pid")
                if pid != self.process:
                    self.report(f"Attached to Momodora 1.07 (PID {pid}).")
                    self.process = pid
                    self.reset_inventory_tracking()
                    self.failures.clear()
                    if self.audit:
                        self.audit(f"trace={trace} attached pid={pid}")
                if await game.request("in-game") != "True":
                    self.reset_inventory_tracking()
                    self.status("Waiting for a loaded Momodora save.")
                    if self.audit and self.last_inventory != "no loaded save":
                        self.audit(f"trace={trace} no loaded save")
                        self.last_inventory = "no loaded save"
                    self.failures.clear()
                    return

                settled = self.loaded_on_previous_poll
                self.loaded_on_previous_poll = True
                self.status("Momodora save loaded." if settled else "Waiting for the loaded save to settle.")
                earned = self.earned_items()
                enabled = self.can_restore()
                in_conversation = enabled and earned is not None and await game.request("conversation") == "True"
                if self.audit:
                    await self.observe(game, trace, "observed")
                    summary = dict(sorted(Counter(earned).items())) if earned is not None else None
                    decision = (enabled, in_conversation, settled, summary)
                    if decision != self.last_decision:
                        self.audit(f"trace={trace} enabled={enabled} conversation={in_conversation} settled={settled} earned={summary}")
                        self.last_decision = decision
                if earned is not None and enabled and settled and not in_conversation:
                    totals = item_totals(earned)
                    desired = ",".join(f"{item}:{count}" for item, count in sorted(totals.items())) or "-"
                    try:
                        managed = ",".join(map(str, sorted(self.managed_items()))) or "-"
                        diff = await game.request(f"trim-inventory {desired} {managed}")
                    except BridgeError as error:
                        if str(error) != self.last_trim_error:
                            self.report(f"Inventory sync waiting: {error}")
                            self.last_trim_error = str(error)
                        return
                    self.last_trim_error = None
                    if diff:
                        self.report(f"Removed excess inventory for this room. {diff}")
                        if self.audit:
                            self.audit(f"trace={trace} trim result={diff}")
                    changed = bool(diff)
                    restored = []
                    async for item, error in reconcile_inventory(game, totals):
                        name = self.item_name(item)
                        if error is None:
                            changed = True
                            if item not in self.announced_deliveries:
                                restored.append(name)
                            if self.audit:
                                self.audit(f"trace={trace} reconcile item={item} quantity={earned.count(item)} result=wrote")
                            self.report(f"Restored {name}. Save at a bell to keep the change.")
                            self.failures.pop(item, None)
                        elif self.failures.get(item) != error:
                            if self.audit:
                                self.audit(f"trace={trace} reconcile item={item} quantity={earned.count(item)} error={error}")
                            self.report(f"Could not restore {name}: {error}")
                            self.failures[item] = error
                    self.announced_deliveries.difference_update(totals)
                    if restored and self.on_restore:
                        self.on_restore(restored)
                    if changed:
                        await self.observe(game, trace, "after reconciliation")
        except (BridgeError, OSError, asyncio.TimeoutError) as error:
            if self.process is not None and self.audit:
                self.audit(f"trace={trace} disconnected error={error or type(error).__name__}")
            self.process = None
            self.reset_inventory_tracking()
            self.last_inventory = None
            self.last_decision = None
            self.failures.clear()
            self.status(f"Waiting for Momodora bridge/game: {error or type(error).__name__}")

    async def run(self):
        while True:
            await self.poll()
            await asyncio.sleep(1)
