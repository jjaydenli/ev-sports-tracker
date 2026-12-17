"""Golden / characterization test for the EV engine on a real ranked board.

Re-bless after an intended engine change with:
pytest --snapshot-update tests/integration/test_engine_golden.py
"""

from __future__ import annotations

import json
from pathlib import Path

from syrupy.assertion import SnapshotAssertion

from config.pipeline_sources import BOOK_SOURCES, DFS_SOURCES
from core.engine import (
    compute_match_stats,
    find_ev_opportunities,
    list_unmatched_betr_props,
)

_SCENARIO_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "scenarios"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _load(name: str) -> dict:
    return json.loads((_SCENARIO_DIR / name).read_text())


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


def test_golden_match_stats_count_what_the_board_prices() -> None:
    board = _load(_GOLDEN_BOARD)
    books = {"fanduel_props": board["fd"], "espn_props": board["espn"]}

    def label(prop: dict) -> str:
        return "|".join(str(prop.get(k)) for k in ("player", "market", "line", "league", "event_start", "is_live"))

    priced = {label(p) for p in board["betr"] if find_ev_opportunities([p], board["dk"], **books)}
    counted = {
        label(p)
        for p in board["betr"]
        if compute_match_stats([p], board["dk"], **books)["matched_keys"] == 1
    }
    not_listed = {
        label(p)
        for p in board["betr"]
        if not list_unmatched_betr_props([p], board["dk"], **books)
    }
    assert counted == priced, (
        f"stats only: {sorted(counted - priced)}; board only: {sorted(priced - counted)}"
    )
    assert not_listed == priced, (
        f"unlisted only: {sorted(not_listed - priced)}; board only: {sorted(priced - not_listed)}"
    )
    stats = compute_match_stats(board["betr"], board["dk"], **books)
    assert stats["matched_keys"] == len(priced)
