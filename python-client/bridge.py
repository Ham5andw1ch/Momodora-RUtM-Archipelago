"""TCP transport and handshake for the Momodora memory bridge."""
import asyncio
from contextlib import asynccontextmanager
import sys

try:
    from .constants import BRIDGE_GREETING, BRIDGE_PROTOCOL, HOST, MOD_VERSION, PORT
except ImportError:
    from constants import BRIDGE_GREETING, BRIDGE_PROTOCOL, HOST, MOD_VERSION, PORT


class BridgeError(RuntimeError):
    """An error reported by or caused by protocol incompatibility."""


class MemoryHost:
    """One framed, line-oriented connection to the memory host."""

    def __init__(self, reader, writer):
        """Keep the reader and writer together for one negotiated bridge session."""
        self.reader = reader
        self.writer = writer

    async def read_reply(self):
        """Read a bounded-time reply and translate an error response into BridgeError."""
        line = await asyncio.wait_for(self.reader.readline(), timeout=2)
        if not line:
            raise ConnectionError("The Momodora memory bridge disconnected.")
        status, _, value = line.decode("utf-8", errors="replace").rstrip("\r\n").partition("\t")
        if status != "ok":
            raise BridgeError(value or "The Momodora memory bridge disconnected.")
        return value

    async def request(self, command):
        """Send one ASCII command and wait for its corresponding reply."""
        self.writer.write((command + "\n").encode("ascii"))
        await asyncio.wait_for(self.writer.drain(), timeout=2)
        return await self.read_reply()


@asynccontextmanager
async def open_game():
    """Open a bridge connection after verifying the exact release handshake."""
    # Preserve the compatibility patch points in the legacy top-level module.
    legacy = sys.modules.get("game")
    host = legacy.HOST if legacy is not None and hasattr(legacy, "HOST") else HOST
    port = legacy.PORT if legacy is not None and hasattr(legacy, "PORT") else PORT
    reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=2)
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


class GameplaySync:
    """Own the Launcher bridge gate and serialize pause with live sessions."""

    def __init__(self, connect=open_game):
        """Start enabled and keep the transport replaceable for tests."""
        self.enabled = True
        self._connect = connect
        self._session_lock = asyncio.Lock()

    @asynccontextmanager
    async def open_game(self):
        """Reject paused reads and writes before opening a socket."""
        async with self._session_lock:
            if not self.enabled:
                raise BridgeError("Gameplay sync is off. Use /gameplay_sync on to resume.")
            async with self._connect() as game:
                yield game

    async def set_enabled(self, enabled, cleanup):
        """Drain the active session and let only pause cleanup use the stopped transport."""
        async with self._session_lock:
            self.enabled = enabled
            if not enabled:
                await cleanup(self._connect)
