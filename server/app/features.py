"""Server-level feature toggles driven by environment variables."""
from __future__ import annotations

import os

from .games import Game

_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off"}


def _flag(name: str, default: bool = True) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    val = raw.strip().lower()
    if val in _TRUTHY:
        return True
    if val in _FALSY:
        return False
    return default


def ai_coach_enabled() -> bool:
    return _flag("FEATURE_AI_COACH", True)


def tabletop_enabled() -> bool:
    return _flag("FEATURE_TABLETOP", True)


def invites_enabled() -> bool:
    return _flag("FEATURE_INVITES", True)


def oidc_enabled() -> bool:
    return _flag("FEATURE_OIDC", True)


def enabled_games() -> tuple[Game, ...]:
    games: list[Game] = []
    if _flag("FEATURE_RIFTBOUND", True):
        games.append("riftbound")
    if _flag("FEATURE_MAGIC", True):
        games.append("magic")
    return tuple(games) if games else ("riftbound",)


def game_enabled(game: Game) -> bool:
    return game in enabled_games()
