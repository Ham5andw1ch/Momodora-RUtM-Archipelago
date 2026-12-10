"""Munny balance synchronization for one team-and-slot room scope."""
import time


class MunnySync:
    """Track the confirmed Munny Balance and bell saves awaiting server confirmation."""

    def __init__(self, team, slot, send, *, save_sync=False):
        """Scope the server balance to one team and slot and track writes awaiting confirmation."""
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
        """Fetch the authoritative balance again while retaining the last bell-saved value."""
        self.active = True
        self.balance = None
        self.pending = None

    def receive(self, command, packet):
        """Accept an initial balance or a reply matching the outstanding replacement."""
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
        """Restore the server balance across save transitions and publish ordinary gameplay changes."""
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
        """Restore the balance on load and capture the exact sample seen at a bell save."""
        if not self.active or sample.munny is None:
            return
        if self.save_loaded:
            if saved_at_bell:
                self.sealed_balance = sample.munny
            return
        if self.balance is None:
            return

        # Restore the last bell save even if its server acknowledgement is still
        # in flight. This also covers a reload during a same-room reconnect.
        balance = self.sealed_balance if self.sealed_balance is not None else self.balance
        if sample.munny != balance:
            command = (f"restore-munny {sample.munny} {sample.deaths:.16g} {balance}"
                       f" {sample.process} {sample.saves:.16g}")
            if await game.request(command) != "True":
                return
        self.save_loaded = True

    async def flush_saved_balance(self):
        """Retry an outstanding write before publishing a newer bell-saved balance."""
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
        """Record the replacement before sending so a fast reply can confirm it."""
        self.pending = balance
        self.retry_at = time.monotonic() + 3
        await self.send([{"cmd": "Set", "key": self.key, "want_reply": True,
                          "operations": [{"operation": "replace", "value": balance}]}])
