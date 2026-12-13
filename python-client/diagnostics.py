"""User-facing bridge diagnostics and the inventory audit log."""
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import time

try:
    from .bridge import open_game
except ImportError:
    from bridge import open_game


def inventory_log():
    """Return the rotating inventory audit log path and logger callback."""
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


async def game_status(item_name=str, *, connect=open_game):
    """Summarize a loaded game and its bridge-visible inventory."""
    async with connect() as game:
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
