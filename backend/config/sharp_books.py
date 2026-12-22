"""Registry of sharp-book resolution strategies for multi-book EV assembly."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SharpBookConfig:
    name: str
    ev_priority: int  # lower = preferred EV source
    milestone_fallback: bool


SHARP_BOOKS: list[SharpBookConfig] = [
    SharpBookConfig(
        "DraftKings",
        ev_priority=1,
        milestone_fallback=True,
    ),
    SharpBookConfig(
        "FanDuel",
        ev_priority=2,
        milestone_fallback=True,
    ),
    SharpBookConfig(
        "ESPN",
        ev_priority=3,
        milestone_fallback=True,
    ),
]

SHARP_BOOK_BY_NAME: dict[str, SharpBookConfig] = {b.name: b for b in SHARP_BOOKS}
