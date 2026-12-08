"""Local TCP connection to the Momodora memory bridge."""
import asyncio
from collections import Counter
from contextlib import asynccontextmanager
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from pkgutil import get_data
import time
from uuid import uuid4

HOST = "127.0.0.1"
PORT = 43807
BRIDGE_PROTOCOL = "momodora-memory/2"
MOD_VERSION = (get_data(__package__, "VERSION").decode("ascii") if __package__
               else (Path(__file__).resolve().parent.parent / "VERSION").read_text(encoding="ascii")).strip()
BRIDGE_GREETING = f"{BRIDGE_PROTOCOL} {MOD_VERSION}"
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
        if not line:
            raise ConnectionError("The Momodora memory bridge disconnected.")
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
        protocol, _, version = (await game.read_reply()).partition(" ")
        if protocol != BRIDGE_PROTOCOL or version != MOD_VERSION:
            bridge_version = version or ("legacy" if protocol == "momodora-memory/1" else "unknown")
            raise BridgeError(
                f"Momodora bridge version mismatch (client v{MOD_VERSION}, bridge {bridge_version}). "
                "Install the client and bridge from the same release and restart both."
            )
        if await game.request(f"hello {BRIDGE_GREETING}") != BRIDGE_GREETING:
            raise BridgeError("The Momodora memory bridge did not confirm the version handshake.")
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


async def reconcile_inventory(game, counts, temporary=None, guard=""):
    temporary = temporary or {}
    for item, quantity in counts.items():
        try:
            command = f"reconcile {item} {quantity}"
            if item in temporary:
                command += f" {guard}"
            changed = await game.request(command)
        except BridgeError as error:
            yield item, None, str(error)
        else:
            if changed in ("True", "FlagOnly"):
                yield item, changed, None


class MunnySync:
    """Synchronize one authenticated team's slot balance with a loaded game."""

    def __init__(self, team, slot, send, *, save_sync=False):
        self.key = f"momo4_munny_{team}_{slot}"
        self.send = send
        self.active = True
        self.balance = None
        self.pending = None
        self.retry_at = 0
        self.deaths = None
        self.save_sync = save_sync
        self.save_loaded = False
        self.sealed_balance = None

    def reconnect(self):
        self.active = True
        self.balance = None
        self.pending = None

    def receive(self, command, packet):
        if not self.active:
            return
        if command == "Retrieved" and self.key in packet.get("keys", {}):
            value = packet["keys"][self.key]
            if value is None or (type(value) is int and 0 <= value <= 2**31 - 1):
                self.balance = 0 if value is None else value
        elif (command == "SetReply" and packet.get("key") == self.key
              and self.pending is not None and packet.get("value") == self.pending):
            self.balance = self.pending
            self.pending = None
            if self.sealed_balance == self.balance:
                self.sealed_balance = None

    async def poll(self, game):
        if not self.active or self.balance is None:
            return
        sample = await game.request("munny")
        if not self.active:
            return
        if not sample:
            self.deaths = None
            return
        balance, deaths = sample.split("|")
        balance = int(balance)
        if self.pending is not None:
            if time.monotonic() >= self.retry_at:
                await self.publish(self.pending)
            return
        if self.deaths != deaths and balance != self.balance:
            if await game.request(f"restore-munny {balance} {deaths} {self.balance}") != "True":
                return
        elif balance != self.balance:
            await self.publish(balance)
        self.deaths = deaths

    async def observe_save(self, game, sample, saved_at_bell):
        if not self.active or sample.munny is None:
            return
        if self.save_loaded:
            if saved_at_bell:
                self.sealed_balance = sample.munny
            return
        if self.balance is None:
            return

        balance = self.sealed_balance if self.sealed_balance is not None else self.balance
        if sample.munny != balance:
            command = (f"restore-munny {sample.munny} {sample.deaths:.16g} {balance}"
                       f" {sample.process} {sample.saves:.16g}")
            if await game.request(command) != "True":
                return
        self.save_loaded = True

    async def flush_saved_balance(self):
        if not self.active or self.balance is None:
            return
        if self.pending is not None:
            if time.monotonic() >= self.retry_at:
                await self.publish(self.pending)
        elif self.sealed_balance is not None:
            if self.sealed_balance == self.balance:
                self.sealed_balance = None
            else:
                await self.publish(self.sealed_balance)

    async def publish(self, balance):
        self.pending = balance
        self.retry_at = time.monotonic() + 3
        await self.send([{"cmd": "Set", "key": self.key, "want_reply": True,
                          "operations": [{"operation": "replace", "value": balance}]}])


# Periodic inventory observation and history-gated reconciliation.
class GameWatcher:
    def __init__(self, earned_items, report, can_restore, item_name=str, audit=None, managed_items=None,
                 on_restore=None, on_attach=None, munny_sync=None, trim_guard=None, temporary_items=None):
        self.earned_items = earned_items
        self.managed_items = managed_items or (lambda: ())
        self.report = report
        self.can_restore = can_restore
        self.item_name = item_name
        self.last_message = None
        self.bridge_connected = False
        self.bridge_writable = None
        self.bridge_build = None
        self.game_version = None
        self.bridge_error = None
        self.inventory_state = "Waiting for game"
        self.inventory_revision = 0
        self.process = None
        self.failures = {}
        self.audit = audit
        self.last_inventory = None
        self.last_decision = None
        self.loaded_on_previous_poll = False
        self.last_trim_error = None
        self.on_restore = on_restore
        self.on_attach = on_attach
        self.munny_sync = munny_sync or (lambda: None)
        self.last_munny_error = None
        self.trim_guard = trim_guard or (lambda: "")
        self.temporary_items = temporary_items or (lambda: ())
        self.announced_deliveries = set()

    def note_deliveries(self, items):
        if self.loaded_on_previous_poll and self.can_restore():
            self.announced_deliveries.update(items)

    def invalidate_sync(self):
        self.inventory_revision += 1
        self.inventory_state = "Waiting to reconcile"

    def reset_inventory_tracking(self):
        self.loaded_on_previous_poll = False
        munny = self.munny_sync()
        if munny:
            munny.deaths = None
        self.announced_deliveries.clear()
        self.last_trim_error = None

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
        revision = self.inventory_revision
        connected = False
        try:
            async with open_game() as game:
                connected = self.bridge_connected = True
                info = await game.request("bridge-info")
                writable, _, self.bridge_build = info.partition("|")
                self.bridge_writable = {"True": True, "False": False}.get(writable)
                pid = await game.request("pid")
                self.game_version = "1.07"
                self.bridge_error = None
                if pid != self.process:
                    self.report(f"Attached to Momodora 1.07 (PID {pid}).")
                    self.process = pid
                    if self.on_attach:
                        self.on_attach()
                    self.reset_inventory_tracking()
                    self.failures.clear()
                    if self.audit:
                        self.audit(f"trace={trace} attached pid={pid}")
                if await game.request("in-game") != "True":
                    self.reset_inventory_tracking()
                    self.inventory_state = "Waiting for a save"
                    self.status("Waiting for a loaded Momodora save.")
                    if self.audit and self.last_inventory != "no loaded save":
                        self.audit(f"trace={trace} no loaded save")
                        self.last_inventory = "no loaded save"
                    self.failures.clear()
                    return

                settled = self.loaded_on_previous_poll
                self.loaded_on_previous_poll = True
                self.status("Momodora save loaded." if settled else "Waiting for the loaded save to settle.")
                munny = self.munny_sync()
                if munny and not munny.save_sync:
                    if settled and self.can_restore() and self.bridge_writable is True:
                        try:
                            await munny.poll(game)
                        except BridgeError as error:
                            munny.deaths = None
                            if str(error) != self.last_munny_error:
                                self.report(f"Munny sync waiting: {error}")
                            self.last_munny_error = str(error)
                        else:
                            self.last_munny_error = None
                    else:
                        munny.deaths = None
                earned = self.earned_items()
                enabled = self.can_restore()
                in_conversation = enabled and earned is not None and await game.request("conversation") == "True"
                if not enabled:
                    self.inventory_state = "Paused"
                elif self.bridge_writable is False:
                    self.inventory_state = "Read-only"
                elif earned is None:
                    self.inventory_state = "Waiting for room items"
                elif not settled:
                    self.inventory_state = "Waiting for save to settle"
                elif in_conversation:
                    self.inventory_state = "Paused during dialogue"
                if self.audit:
                    await self.observe(game, trace, "observed")
                    summary = dict(sorted(Counter(earned).items())) if earned is not None else None
                    decision = (enabled, in_conversation, settled, summary)
                    if decision != self.last_decision:
                        self.audit(f"trace={trace} enabled={enabled} conversation={in_conversation} settled={settled} earned={summary}")
                        self.last_decision = decision
                if (earned is not None and enabled and settled and not in_conversation
                        and self.bridge_writable is not False and revision == self.inventory_revision):
                    guard = self.trim_guard()
                    if guard is None:
                        return
                    temporary = item_totals(self.temporary_items())
                    totals = item_totals(earned) + temporary
                    desired = ",".join(f"{item}:{count}" for item, count in sorted(totals.items())) or "-"
                    try:
                        managed = ",".join(map(str, sorted(self.managed_items()))) or "-"
                        command = f"trim-inventory {desired} {managed}"
                        diff = await game.request(f"{command} {guard}" if guard else command)
                    except BridgeError as error:
                        self.inventory_state = "Sync blocked"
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
                    failed = False
                    if revision != self.inventory_revision:
                        return
                    async for item, result, error in reconcile_inventory(game, totals, temporary, guard):
                        if revision != self.inventory_revision:
                            return
                        name = self.item_name(item)
                        if error is None:
                            changed = True
                            if result == "FlagOnly":
                                if self.audit:
                                    self.audit(f"trace={trace} reconcile item={item} result=door-flag-repaired")
                                self.failures.pop(item, None)
                                continue
                            if item in temporary:
                                self.report(f"Granted temporary {name} from a queued check.")
                            else:
                                if item not in self.announced_deliveries:
                                    restored.append(name)
                                self.report(f"Restored {name} from Archipelago.")
                            if self.audit:
                                self.audit(f"trace={trace} reconcile item={item} quantity={totals[item]} result=wrote")
                            self.failures.pop(item, None)
                        else:
                            failed = True
                        if error is not None and self.failures.get(item) != error:
                            if self.audit:
                                self.audit(f"trace={trace} reconcile item={item} quantity={totals[item]} error={error}")
                            self.report(f"Could not restore {name}: {error}")
                            self.failures[item] = error
                    if revision == self.inventory_revision:
                        self.inventory_state = ("Sync blocked" if failed else
                                                "Restoring inventory" if changed else "In sync")
                    self.announced_deliveries.difference_update(totals)
                    if restored and self.on_restore:
                        self.on_restore(restored)
                    if changed:
                        await self.observe(game, trace, "after reconciliation")
        except (BridgeError, OSError, asyncio.TimeoutError) as error:
            if self.process is not None and self.audit:
                self.audit(f"trace={trace} disconnected error={error or type(error).__name__}")
            self.bridge_connected = connected and isinstance(error, BridgeError)
            if not self.bridge_connected:
                self.bridge_writable = self.bridge_build = None
            self.bridge_error = str(error) or type(error).__name__
            self.game_version = "Unsupported" if self.bridge_error.startswith("Unsupported game build.") else None
            self.inventory_state = "Waiting for game"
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
