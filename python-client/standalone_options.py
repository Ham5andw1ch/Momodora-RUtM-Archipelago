"""Options provided by the launcher-enabled distribution."""
from dataclasses import dataclass

from Options import Toggle

from .Settings import Momo4Options as UpstreamOptions, make_option_slot_data as upstream_slot_data


class SaveSync(Toggle):
    """Send location checks when you save at a bell. Unsaved checks are lost on death or reload."""
    display_name = "Save Sync"


@dataclass
class Momo4Options(UpstreamOptions):
    save_sync: SaveSync


def make_option_slot_data(options: Momo4Options):
    return {**upstream_slot_data(options), "save_sync": options.save_sync.value}
