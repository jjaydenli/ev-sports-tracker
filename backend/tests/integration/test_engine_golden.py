"""Golden / characterization tests for the EV engine.

Each test calls find_ev_opportunities on a
hand-curated scenario board, normalises the output to a deterministic dict, and
compares against a syrupy snapshot.  When engine behaviour intentionally changes,
re-bless with:  pytest --snapshot-update tests/integration/test_engine_golden.py
"""

from __future__ import annotations

import json
from pathlib import Path

from syrupy.assertion import SnapshotAssertion

from config.pipeline_sources import BOOK_SOURCES, DFS_SOURCES
from core.engine import find_ev_opportunities

_SCENARIO_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "scenarios"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _load(name: str) -> dict:
    return json.loads((_SCENARIO_DIR / name).read_text())


def _call_engine(scenario: dict) -> list[dict]:
    return find_ev_opportunities(
        scenario["betr_props"],
        scenario["dk_props"],
        fanduel_props=scenario.get("fd_props"),
        espn_props=scenario.get("espn_props"),
    )


def _clean_row(row: dict) -> dict:
    """Snapshot-safe normalised row: round floats, drop non-deterministic timestamps."""
    return {
        "player": row["player"],
        "market": row["market"],
        "line": float(row["line"]),
        "side": row["side"],
        "ev": round(row["ev"], 4),
        "ev_pct": round(row["ev_pct"], 2),
        "side_hit_pct": round(row["side_hit_pct"], 2),
        "plus_ev": row["plus_ev"],
        "line_source": row["line_source"],
        "sharp_books": row["sharp_books"],
        "dk_over_odds": row.get("dk_over_odds"),
        "dk_under_odds": row.get("dk_under_odds"),
        "fd_over_odds": row.get("fd_over_odds"),
        "fd_under_odds": row.get("fd_under_odds"),
        "espn_over_odds": row.get("espn_over_odds"),
        "espn_under_odds": row.get("espn_under_odds"),
        "corroborated": row.get("corroborated"),
        "milestone_admitted": row.get("milestone_admitted"),
    }


def _clean_rows(rows: list[dict]) -> list[dict]:
    return [_clean_row(r) for r in rows]


# ---------------------------------------------------------------------------
# Phase 1, step 4 — one test per scenario
# ---------------------------------------------------------------------------


def test_s1_clean_single_book_ou(snapshot: SnapshotAssertion) -> None:
    """Single DK O/U match at exact Betr line; over is +EV."""
    scenario = _load("s1_clean_single_book_ou.json")
    rows = _call_engine(scenario)
    assert _clean_rows(rows) == snapshot


def test_s2_multi_book_consensus(snapshot: SnapshotAssertion) -> None:
    """DK + FD + ESPN all exact at Betr line → multi_book_consensus adjustment."""
    scenario = _load("s2_multi_book_consensus.json")
    rows = _call_engine(scenario)
    assert _clean_rows(rows) == snapshot
    assert rows
    assert all(r["line_source"] == "multi_book_consensus" for r in rows)


def test_s3_milestone_devig_admission(snapshot: SnapshotAssertion) -> None:
    """DK milestone ladder, two rungs — ladder-normalised devig, milestone_admitted=True."""
    scenario = _load("s3_milestone_devig_admission.json")
    rows = _call_engine(scenario)
    assert _clean_rows(rows) == snapshot
    plus_ev_rows = [r for r in rows if r["plus_ev"]]
    assert plus_ev_rows, "expected at least one milestone +EV opportunity"
    assert all(r["milestone_admitted"] for r in plus_ev_rows)


def test_s4_o05_hits_total_bases_borrow(snapshot: SnapshotAssertion) -> None:
    """Betr hits o0.5 with no DK hits line — borrows DK total_bases 0.5."""
    scenario = _load("s4_o05_hits_total_bases_borrow.json")
    rows = _call_engine(scenario)
    assert _clean_rows(rows) == snapshot
    assert rows, "borrow should produce at least one opportunity"


def test_s5_event_hour_doubleheader_split(snapshot: SnapshotAssertion) -> None:
    """Doubleheader: Betr at 17:00 matches only the DK prop sharing hour 17, not 23."""
    scenario = _load("s5_event_hour_doubleheader_split.json")
    rows = _call_engine(scenario)
    assert _clean_rows(rows) == snapshot
    # Must have matched exactly one game (the 17:xx DK prop)
    assert rows, "expected a match to the 17-hour DK prop"
    # DK at hour 23 must NOT appear — over_odds for that prop is -135
    over_rows = [r for r in rows if r["side"] == "over"]
    assert over_rows, "expected over opportunity"
    dk_over = over_rows[0]["dk_over_odds"]
    assert dk_over == -140, f"expected DK -140 (hour 17 prop), got {dk_over}"


def test_s6_ambiguous_sharp_ladder_collision(snapshot: SnapshotAssertion) -> None:
    """Conflicting DK odds at same player|market|hour|line → collision drop, 0 opps."""
    scenario = _load("s6_ambiguous_sharp_ladder_collision.json")
    rows = _call_engine(scenario)
    assert rows == []
    assert rows == snapshot


_GOLDEN_BOARD = "golden_ranked_board.json"


def test_golden_ranked_board(snapshot: SnapshotAssertion) -> None:
    board = _load(_GOLDEN_BOARD)
    rows = find_ev_opportunities(
        board["betr"],
        board["dk"],
        fanduel_props=board["fd"],
        espn_props=board["espn"],
    )
    assert _clean_rows(rows) == snapshot


def test_golden_board_covers_every_source() -> None:
    board = _load(_GOLDEN_BOARD)
    missing = [s for s in (*DFS_SOURCES, *BOOK_SOURCES) if not board.get(s)]
    assert not missing, f"golden board has no rows for sources: {missing}"
