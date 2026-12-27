import json
from pathlib import Path

import pytest

from core.ev_run_diff import (
    compute_run_diff,
    format_run_diff_summary,
)


def _opp(
    player: str,
    market: str,
    line: float,
    side: str,
    ev: float,
    ev_pct: float,
) -> dict:
    return {
        "player": player,
        "market": market,
        "line": line,
        "side": side,
        "ev": ev,
        "ev_pct": ev_pct,
        "side_hit_pct": 55.0,
        "dk_over_odds": -110,
        "dk_under_odds": -110,
    }


def test_compute_run_diff_buckets():
    previous = [
        _opp("A", "points", 20.5, "over", 0.05, 5.0),
        _opp("B", "rebounds", 5.5, "under", 0.03, 3.0),
        _opp("C", "assists", 7.5, "over", 0.02, 2.0),
        _opp("Same", "steals", 1.5, "over", 0.02, 2.0),
    ]
    current = [
        _opp("A", "points", 20.5, "over", 0.08, 8.0),
        _opp("B", "rebounds", 5.5, "under", 0.01, 1.0),
        _opp("D", "threes", 2.5, "over", 0.04, 4.0),
        _opp("SAME", "steals", 1.5, "over", 0.02, 2.0),
    ]

    diff = compute_run_diff(previous, current)

    assert diff["has_previous"] is True
    assert {row["id"] for row in diff["new"]} == {"d|threes|2.5|over"}
    assert {row["id"] for row in diff["removed"]} == {"c|assists|7.5|over"}
    assert len(diff["improved"]) == 1
    assert diff["improved"][0]["id"] == "a|points|20.5|over"
    assert diff["improved"][0]["ev_delta"] == pytest.approx(0.03)
    assert len(diff["fell"]) == 1
    assert diff["fell"][0]["id"] == "b|rebounds|5.5|under"


def test_an_ev_that_rounds_to_zero_on_both_runs_is_no_change() -> None:
    board = json.loads(
        (Path(__file__).resolve().parents[1] / "fixtures/run_output/current_board.json").read_text(
            encoding="utf-8"
        )
    )
    below = {**board[0], "_case": "just under zero", "ev": -0.0004, "ev_pct": -0.04}
    above = {**board[0], "_case": "just over zero", "ev": 0.0004, "ev_pct": 0.04}

    summary = format_run_diff_summary(compute_run_diff([below], [above]), previous_count=1)

    assert summary == "run diff\nno changes vs previous top 1"
