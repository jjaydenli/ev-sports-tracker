"""Registry of sharp-book resolution strategies for multi-book EV assembly."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SharpBookConfig:
    name: str
    milestone_fallback: bool


SHARP_BOOKS: list[SharpBookConfig] = [
    SharpBookConfig(
        "DraftKings",
        milestone_fallback=True,
    ),
    SharpBookConfig(
        "FanDuel",
        milestone_fallback=True,
    ),
    SharpBookConfig(
        "theScore Bet",
        milestone_fallback=True,
    ),
]

SHARP_BOOK_BY_NAME: dict[str, SharpBookConfig] = {b.name: b for b in SHARP_BOOKS}
