from dataclasses import dataclass
from typing import Callable, Literal

from . import magic, riftbound

Game = Literal["riftbound", "magic"]
DeckValidator = Callable[[dict | None, dict | None, list[tuple[dict, str, int]]], list[dict]]


@dataclass(frozen=True)
class GameConfig:
    deck_zones: tuple[str, ...]
    formats: tuple[str, ...]
    tabletop_zones: tuple[str, ...]
    counted_deck_zones: tuple[str, ...]
    validate_deck: DeckValidator | None = None
    entry_qty_limit: int = 100_000

    @property
    def default_format(self) -> str:
        return self.formats[0]


GAMES: dict[Game, GameConfig] = {
    "riftbound": GameConfig(riftbound.DECK_ZONES, riftbound.FORMATS, riftbound.TABLETOP_ZONES, ("main",),
                            validate_deck=riftbound.check, entry_qty_limit=12),
    "magic": GameConfig(magic.DECK_ZONES, magic.FORMATS, magic.TABLETOP_ZONES, ("main", "commander")),
}
