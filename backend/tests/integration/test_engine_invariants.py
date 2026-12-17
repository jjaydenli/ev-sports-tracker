"""Engine entrypoints return a clean result when a board or a side is missing."""

from __future__ import annotations

import json
from pathlib import Path

from core.engine import find_ev_opportunities
from core.ev_pipeline import run_ev_scan

_EVENT_START = "2026-07-01T18:00:00.000Z"


def _betr(player: str, market: str, line: float, **kw) -> dict:
    return {
        "sportsbook": "Betr",
        "player": player,
        "market": market,
        "line": line,
        "over_odds": -120,
        "under_odds": -120,
        "event_start": _EVENT_START,
        **kw,
    }


def _dk(player: str, market: str, line: float, over: int = -130, under: int = 110) -> dict:
    return {
        "sportsbook": "DraftKings",
        "player": player,
        "market": market,
        "line": line,
        "over_odds": over,
        "under_odds": under,
        "is_main_line": True,
        "event_start": _EVENT_START,
    }


def test_find_ev_opportunities_empty_betr_returns_empty() -> None:
    dk = [_dk("Aaron Judge", "hits", 1.5)]
    assert find_ev_opportunities([], dk) == []


def test_find_ev_opportunities_none_odds_side_not_produced() -> None:
    """If Betr prop has no over_odds, no over opportunity is produced."""
    betr = [
        {
            "sportsbook": "Betr",
            "player": "Aaron Judge",
            "market": "hits",
            "line": 1.5,
            "over_odds": None,
            "under_odds": -120,
            "event_start": _EVENT_START,
        }
    ]
    dk = [_dk("Aaron Judge", "hits", 1.5)]
    rows = find_ev_opportunities(betr, dk)
    assert rows, "expected under-side opportunity to be produced when over_odds is None"
    assert all(r["side"] == "under" for r in rows)


def test_run_ev_scan_returns_empty_when_no_betr_props(tmp_path: Path) -> None:
    """run_ev_scan logs error and returns [] when betr board is empty."""
    (tmp_path / "betr_normalized.json").write_text("[]", encoding="utf-8")
    (tmp_path / "dk_normalized.json").write_text(
        json.dumps([_dk("x", "hits", 1.5)]), encoding="utf-8"
    )
    result = run_ev_scan(tmp_path, normalize_first=False).opportunities
    assert result == []


def test_run_ev_scan_returns_empty_when_no_sharp_props(tmp_path: Path) -> None:
    """run_ev_scan returns [] when all sharp boards are empty."""
    (tmp_path / "betr_normalized.json").write_text(
        json.dumps([_betr("x", "hits", 1.5)]), encoding="utf-8"
    )
    result = run_ev_scan(tmp_path, normalize_first=False).opportunities
    assert result == []
