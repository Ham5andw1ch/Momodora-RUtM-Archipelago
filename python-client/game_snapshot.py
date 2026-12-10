"""Typed decoding for compact bridge gameplay observations."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Snapshot:
    """One live room, save, health, inventory, and player-form observation."""

    room: int
    saves: float
    deaths: float
    health: float
    cutscene: float
    conversation: bool
    sources: frozenset[int]
    spider: float
    room_sources: frozenset[int]
    player_form: float | None = None
    process: int | None = None
    munny: int | None = None

    @classmethod
    def parse(cls, payload):
        """Decode the positional gameplay response shared with GameMemory.ObserveGameplay, including the optional Save Sync balance."""
        room, saves, deaths, health, cutscene, talking, sources, spider, room_sources, *form = payload.split("|")
        return cls(
            int(room), float(saves), float(deaths), float(health), float(cutscene),
            talking == "True",
            frozenset(int(source) for source in sources.split(",") if source), float(spider),
            frozenset(int(source) for source in room_sources.split(",") if source),
            float(form[0]) if form else None,
            int(form[1]) if len(form) > 1 else None,
            int(form[2]) if len(form) > 2 else None,
        )
