"""Golden / characterization test for the EV engine on a real ranked board.

Re-bless after an intended engine change with:
pytest --snapshot-update tests/integration/test_engine_golden.py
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
