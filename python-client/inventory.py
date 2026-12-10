"""History-gated inventory reconciliation and its periodic game watcher."""
import asyncio
from collections import Counter
from uuid import uuid4

try:
    from .bridge import BridgeError, open_game
except ImportError:
    from bridge import BridgeError, open_game

try:
    from .constants import FINAL_BOSS_CLEAR
except ImportError:
    from constants import FINAL_BOSS_CLEAR


def item_totals(earned_items):
    """Count inventory items and skip special IDs such as the final-boss marker."""
    return Counter(item for item in earned_items if 0 < item < FINAL_BOSS_CLEAR)


async def reconcile_inventory(game, counts, temporary=None, guard=""):
    """Ask the bridge to restore quantities and report writes or blocked items.

    Temporary grants carry the live save guard because an unsaved pickup can
    disappear while the client is waiting for a bridge reply.
    """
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


class GameWatcher:
    """Coordinate attachment, save readiness, and inventory sync for both clients."""

    def __init__(self, earned_items, report, can_restore, item_name=str, audit=None, managed_items=None,
                 on_restore=None, on_attach=None, munny_sync=None, trim_guard=None, temporary_items=None,
                 open_game_func=None, poll_enabled=None):
        """Accept live state callbacks because the room and its settings can change between polls."""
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
        self.open_game_func = open_game_func or open_game
        self.poll_enabled = poll_enabled or (lambda: True)

    def note_deliveries(self, items):
        """Track already announced deliveries so restoration does not toast them twice."""
        if self.loaded_on_previous_poll and self.can_restore():
            self.announced_deliveries.update(items)

    def invalidate_sync(self):
        """Invalidate in-flight reconciliation when room history or sync settings change."""
        self.inventory_revision += 1
        self.inventory_state = "Waiting to reconcile"

    def reset_inventory_tracking(self):
        """Require a fresh settled-save observation after leaving a save or switching processes."""
        self.loaded_on_previous_poll = False
        munny = self.munny_sync()
        if munny:
            munny.deaths = None
        self.announced_deliveries.clear()
        self.last_trim_error = None

    async def observe(self, game, trace, stage):
        """Record changed inventory observations with a trace ID for matching bridge audit entries."""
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
        """Report readiness transitions once instead of logging them every poll."""
        if message != self.last_message:
            self.last_message = message
            self.report(message)

    async def poll(self):
        """Poll one bridge session and reconcile once room and save data are ready.

        Capture the inventory revision so reconnects or settings changes can
        invalidate the remaining work while a bridge request is in flight.
        """
        if not self.poll_enabled():
            return
        trace = uuid4().hex[:12] if self.audit else None
        revision = self.inventory_revision
        connected = False
        try:
            async with self.open_game_func() as game:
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

                # A first loaded observation can arrive while the game is still
                # rebuilding inventory. Wait for another poll before restoring it.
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
                    # None means Save Sync has no usable observation. An empty
                    # string means the slot does not require a Save Sync guard.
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
                    # The room may have updated item history while trim was in
                    # flight. Check the revision before issuing further writes.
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
                                self.report(f"Granted temporary {name} from a locally recorded check.")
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
        """Keep the inventory watcher polling while its owning client is active."""
        while True:
            await self.poll()
            await asyncio.sleep(1)
