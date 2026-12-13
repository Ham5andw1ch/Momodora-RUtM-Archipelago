"""Shared identifiers and versioned package constants."""
from pathlib import Path
from pkgutil import get_data

HOST = "127.0.0.1"
PORT = 43807
BRIDGE_PROTOCOL = "momodora-memory/2"
MOD_VERSION = (get_data(__package__, "VERSION").decode("ascii") if __package__
               else (Path(__file__).resolve().parent.parent / "VERSION").read_text(encoding="ascii")).strip()
BRIDGE_GREETING = f"{BRIDGE_PROTOCOL} {MOD_VERSION}"
GAME = "Momodora 4 - Reverie Under the Moonlight"
FINAL_BOSS_CLEAR = 55
POOL_ITEMS = frozenset(range(1, FINAL_BOSS_CLEAR)) - {
    1, 3, 12, 16, 19, 20, 22, 28, 29, 30, 32, 33, 42, 45,
}
