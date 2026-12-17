"""Whole ``./ev`` closing output, pinned for review of layout changes.

Re-bless with:
    pytest --snapshot-update tests/integration/test_run_output_golden.py
"""

from __future__ import annotations

import io
import json
import sys
from functools import partial
from pathlib import Path

import pytest
from loguru import logger
from syrupy.assertion import SnapshotAssertion

from core import pipeline_timing
from core.ev_run_diff import compute_run_diff
from core.pipeline_runner import configure_logging, format_closing_output
from core.pipeline_timing import PipelineTimer, format_source_times

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "run_output"


def _load(name: str):
    return json.loads((_FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _timing_block(monkeypatch: pytest.MonkeyPatch) -> str:
    clock = [0.0]
    monkeypatch.setattr(pipeline_timing.time, "perf_counter", lambda: clock[0])
    timer = PipelineTimer()

    def replay(stages: list[dict]) -> None:
        for stage in stages:
            started = clock[0]
            detail = partial(format_source_times, stage["sources"]) if "sources" in stage else None
            with timer.stage(stage["label"], detail):
                clock[0] = started + stage["seconds"]

    replay(_load("timing"))
    return timer.format_summary(total=clock[0])


def _through_cli(monkeypatch: pytest.MonkeyPatch, messages: list[str]) -> str:
    monkeypatch.delenv("LOGURU_LEVEL", raising=False)
    out = io.StringIO()
    configure_logging(out)
    try:
        for message in messages:
            logger.info(message)
    finally:
        logger.remove()
        logger.add(sys.__stderr__)
    return out.getvalue()


def _second_run(monkeypatch: pytest.MonkeyPatch, *, color: bool) -> str:
    board = _load("current_board")
    previous = _load("previous_board")
    messages = format_closing_output(
        stats=_load("match_stats"),
        board=board,
        run_diff=compute_run_diff(previous, board),
        previous_count=len(previous),
        timing=_timing_block(monkeypatch),
        elapsed=26.5,
        min_ev=None,
        color=color,
    )
    return _through_cli(monkeypatch, messages)


@pytest.mark.parametrize("color", [False, True], ids=["plain", "tty"])
def test_golden_closing_output(
    monkeypatch: pytest.MonkeyPatch, snapshot: SnapshotAssertion, color: bool
) -> None:
    assert _second_run(monkeypatch, color=color) == snapshot


def test_golden_closing_output_first_run_with_min_ev_and_a_book_down(
    monkeypatch: pytest.MonkeyPatch, snapshot: SnapshotAssertion
) -> None:
    board = _load("edge_board")
    messages = format_closing_output(
        stats={**_load("match_stats"), "espn_props": 0, "espn_player_markets": 0},
        board=board,
        run_diff=compute_run_diff([], board),
        previous_count=0,
        timing="",
        elapsed=26.5,
        min_ev=0.02,
        color=True,
    )
    assert _through_cli(monkeypatch, messages) == snapshot
