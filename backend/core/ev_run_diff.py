"""Compare consecutive top-N EV scan outputs (run-over-run diff).

``removed`` rows may have been outranked or filtered by ``min_ev`` / ``top_n``,
not necessarily dropped from the Betr board.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.engine import build_prop_key
from core.ev_display import (
    format_columns,
    format_ev_pct,
    format_line,
    format_market,
    format_side,
)

EV_DIFF_FILENAME = "ev_run_diff.json"


def build_opportunity_row_id(row: dict) -> str:
    """Stable id for a ranked opportunity row: player|market|line|side."""
    side = str(row.get("side", "")).strip().lower()
    return f"{build_prop_key(row)}|{side}"


def index_opportunities_by_id(rows: list[dict]) -> dict[str, dict]:
    """Map row id → row; first occurrence wins on duplicates."""
    indexed: dict[str, dict] = {}
    for row in rows:
        row_id = build_opportunity_row_id(row)
        if row_id not in indexed:
            indexed[row_id] = row
    return indexed


def _snapshot_row(row: dict) -> dict[str, Any]:
    """Fields preserved for diff JSON and CLI."""
    return {
        "player": row.get("player"),
        "market": row.get("market"),
        "line": row.get("line"),
        "side": row.get("side"),
        "ev": row.get("ev"),
        "ev_pct": row.get("ev_pct"),
        "side_hit_pct": row.get("side_hit_pct"),
        "dk_over_odds": row.get("dk_over_odds"),
        "dk_under_odds": row.get("dk_under_odds"),
        "fd_over_odds": row.get("fd_over_odds"),
        "fd_under_odds": row.get("fd_under_odds"),
    }


def _changed_entry(
    row_id: str,
    *,
    previous: dict,
    current: dict,
) -> dict[str, Any]:
    prev_ev = float(previous.get("ev") or 0)
    curr_ev = float(current.get("ev") or 0)
    prev_pct = previous.get("ev_pct")
    curr_pct = current.get("ev_pct")
    return {
        "id": row_id,
        "ev_delta": round(curr_ev - prev_ev, 4),
        "ev_pct_delta": round(float(curr_pct) - float(prev_pct), 2)
        if prev_pct is not None and curr_pct is not None
        else None,
        "previous": _snapshot_row(previous),
        "current": _snapshot_row(current),
    }


def compute_run_diff(
    previous: list[dict],
    current: list[dict],
) -> dict[str, Any]:
    """Bucket top-N rows into new, removed, improved, and fell."""
    prev_by_id = index_opportunities_by_id(previous)
    curr_by_id = index_opportunities_by_id(current)
    prev_ids = set(prev_by_id)
    curr_ids = set(curr_by_id)

    new_rows = [
        {"id": row_id, **_snapshot_row(curr_by_id[row_id])}
        for row_id in sorted(curr_ids - prev_ids)
    ]
    removed_rows = [
        {"id": row_id, **_snapshot_row(prev_by_id[row_id])}
        for row_id in sorted(prev_ids - curr_ids)
    ]

    improved: list[dict] = []
    fell: list[dict] = []
    for row_id in sorted(prev_ids & curr_ids):
        prev_row = prev_by_id[row_id]
        curr_row = curr_by_id[row_id]
        prev_ev = float(prev_row.get("ev") or 0)
        curr_ev = float(curr_row.get("ev") or 0)
        if curr_ev > prev_ev:
            improved.append(
                _changed_entry(row_id, previous=prev_row, current=curr_row)
            )
        elif curr_ev < prev_ev:
            fell.append(_changed_entry(row_id, previous=prev_row, current=curr_row))

    return {
        "has_previous": bool(previous),
        "new": new_rows,
        "removed": removed_rows,
        "improved": improved,
        "fell": fell,
    }


_MOVES_SHOWN_PER_BUCKET = 5


def _format_ev_pct(snapshot: dict) -> str:
    text = format_ev_pct(snapshot.get("ev_pct"))
    return f"{text}%" if text else ""


def _visible_moves(entries: list[dict]) -> list[tuple[dict, dict]]:
    moved = [
        entry
        for entry in entries
        if _format_ev_pct(entry["previous"]) != _format_ev_pct(entry["current"])
    ]
    moved.sort(key=lambda entry: -abs(entry["ev_delta"]))
    return [(entry["previous"], entry["current"]) for entry in moved]


def format_run_diff_summary(diff: dict[str, Any] | None, *, previous_count: int) -> str:
    """The ``run diff`` block: the best new props and the biggest EV% moves, in aligned columns."""
    if not diff or not diff.get("has_previous"):
        return ""

    against = f"vs previous top {previous_count}"
    counts = "".join(
        f" · {len(diff[key])} {label}"
        for label, key in (("new", "new"), ("dropped", "removed"))
        if diff.get(key)
    )
    new_by_ev = sorted(diff.get("new") or [], key=lambda row: -float(row.get("ev") or 0))
    no_previous: dict[str, Any] = {}
    buckets = (
        ("new", [(no_previous, row) for row in new_by_ev]),
        ("up", _visible_moves(diff.get("improved") or [])),
        ("down", _visible_moves(diff.get("fell") or [])),
    )
    rows: list[tuple[str, ...]] = []
    for label, moves in buckets:
        for index, (previous, current) in enumerate(moves[:_MOVES_SHOWN_PER_BUCKET]):
            rows.append(
                (
                    label if index == 0 else "",
                    str(current.get("player") or ""),
                    format_side(current.get("side")),
                    format_market(current.get("market")),
                    format_line(current.get("line")) or "",
                    _format_ev_pct(previous),
                    "→" if previous else "",
                    _format_ev_pct(current),
                )
            )
        hidden = len(moves) - _MOVES_SHOWN_PER_BUCKET
        if hidden > 0:
            rows.append(("", f"+{hidden} more", "", "", "", "", "", ""))

    if not rows:
        return f"run diff\n{against}{counts}" if counts else f"run diff\nno changes {against}"
    return "\n".join(["run diff", f"{against}{counts}", *format_columns(rows, "<<<<>><>")])


def write_run_diff_json(diff: dict[str, Any], path: Path) -> None:
    """Persist diff buckets under data/processed."""
    payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        **diff,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, indent=2)
