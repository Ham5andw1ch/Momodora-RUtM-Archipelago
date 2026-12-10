"""Compatibility facade for the Momodora game integration modules.

New code should import bridge, inventory, Munny, diagnostics, and item-policy
ownership directly. This module remains as a stable import surface for existing
Launcher, terminal, and test code.
"""
import time

try:
    from .constants import (BRIDGE_GREETING, BRIDGE_PROTOCOL, FINAL_BOSS_CLEAR,
                            GAME, HOST, MOD_VERSION, POOL_ITEMS, PORT)
    from .bridge import BridgeError, MemoryHost, open_game
    from .diagnostics import game_status, inventory_log
    from .inventory import GameWatcher as _InventoryGameWatcher
    from .inventory import item_totals, reconcile_inventory
    from .item_policy import managed_item_ids
    from .munny import MunnySync
except ImportError:
    from constants import (BRIDGE_GREETING, BRIDGE_PROTOCOL, FINAL_BOSS_CLEAR,
                          GAME, HOST, MOD_VERSION, POOL_ITEMS, PORT)
    from bridge import BridgeError, MemoryHost, open_game
    from diagnostics import game_status, inventory_log
    from inventory import GameWatcher as _InventoryGameWatcher
    from inventory import item_totals, reconcile_inventory
    from item_policy import managed_item_ids
    from munny import MunnySync


class GameWatcher(_InventoryGameWatcher):
    """Compatibility constructor that keeps patchable legacy open_game hooks."""

    def __init__(self, *args, open_game_func=None, **kwargs):
        """Keep the legacy game opener patchable while delegating to the inventory watcher."""
        if open_game_func is not None:
            legacy_open = lambda: open_game_func()
        else:
            legacy_open = lambda: globals()["open_game"]()
        super().__init__(*args, open_game_func=legacy_open, **kwargs)
