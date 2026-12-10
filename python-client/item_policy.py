"""Rules for which Momodora items belong to Archipelago inventory ownership."""
try:
    from .constants import POOL_ITEMS
except ImportError:
    from constants import POOL_ITEMS


def managed_item_ids(settings, locations):
    """Mirror the upstream APWorld pool while respecting this slot's options."""
    items = set(POOL_ITEMS)
    if not settings.get("hard_mode", bool(locations & set(range(31, 39)))):
        items.difference_update({6, 23, 26, 38, 40, 41, 44})
    if not settings.get("bugs", bool(locations & set(range(56, 76)))):
        items.difference_update({25, 34, 39})
    if not settings.get("vitality", bool(locations & set(range(39, 56)))):
        items.discard(54)
    return items
