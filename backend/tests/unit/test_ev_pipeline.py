import contextlib
import json
from pathlib import Path

import pytest
from loguru import logger

from core.ev_pipeline import run_ev_scan
from core.pipeline_artifacts import (
    PRICED_BOARD_FILENAME,
    load_wrapped_board,
    save_wrapped_board,
)

_EVENT_START = "2026-06-19T23:00:00.000Z"
THREE_BOOK_SCENARIO = Path("tests/fixtures/scenarios/s2_multi_book_consensus.json")


def _prop(sportsbook: str, player: str, over: int, under: int) -> dict:
    return {
        "sportsbook": sportsbook,
        "player": player,
        "market": "points",
        "line": 20.5,
        "prop_type": "standard",
        "over_odds": over,
        "under_odds": under,
        "event_start": _EVENT_START,
    }


@pytest.mark.parametrize(
    ("dk_player", "min_ev", "expected_reason"),
    [
        ("Someone Else", None, "none of 1 betr props resolved to an EV-eligible sharp line"),
        # Matched at EV +0.0166 (hand oracle in test_ev_engine), so 0.5 filters it out.
        ("Test Player", 0.5, "nothing reached min_ev=0.5"),
    ],
    ids=["no_match", "below_min_ev"],
)
def test_run_ev_scan_empty_board_says_why(tmp_path, dk_player, min_ev, expected_reason):
    """An empty board is a warning with a reason, not a bare top=0 success line."""
    (tmp_path / "betr_normalized.json").write_text(
        json.dumps([_prop("Betr", "Test Player", -120, -120)]), encoding="utf-8"
    )
    (tmp_path / "dk_normalized.json").write_text(
        json.dumps([_prop("DraftKings", dk_player, -140, 120)]), encoding="utf-8"
    )
    records: list = []
    sink_id = logger.add(lambda message: records.append(message.record), level="INFO")
    try:
        opportunities = run_ev_scan(tmp_path, normalize_first=False, min_ev=min_ev).opportunities
    finally:
        logger.remove(sink_id)

    assert opportunities == []
    warnings = [r["message"] for r in records if r["level"].name == "WARNING"]
    assert any(expected_reason in message for message in warnings), warnings
    assert not any(r["level"].name == "SUCCESS" for r in records)


@pytest.mark.parametrize("only_book", ["fd", "tsb"])
def test_run_ev_scan_prices_from_one_book_alone(tmp_path, only_book):
    scenario = json.loads(THREE_BOOK_SCENARIO.read_text(encoding="utf-8"))
    for source in ("betr", only_book):
        save_wrapped_board(
            tmp_path / f"{source}_normalized.json", run_id="run-1", props=scenario[f"{source}_props"]
        )

    assert run_ev_scan(tmp_path, normalize_first=False, expected_run_id="run-1").opportunities


def test_run_ev_scan_interrupted_write_leaves_a_readable_board(tmp_path, monkeypatch):
    run_id = "run-2"
    save_wrapped_board(
        tmp_path / "betr_normalized.json",
        run_id=run_id,
        props=[_prop("Betr", "Test Player", -120, -120)],
    )
    save_wrapped_board(
        tmp_path / "dk_normalized.json",
        run_id=run_id,
        props=[_prop("DraftKings", "Test Player", -140, 120)],
    )
    save_wrapped_board(tmp_path / PRICED_BOARD_FILENAME, run_id="run-1", props=[])
    real_open = Path.open

    def open_interrupted_on_the_board(path, mode="r", *args, **kwargs):
        file = real_open(path, mode, *args, **kwargs)
        if path.name == PRICED_BOARD_FILENAME and "w" in mode:
            file.close()
            raise KeyboardInterrupt
        return file

    monkeypatch.setattr(Path, "open", open_interrupted_on_the_board)
    with contextlib.suppress(KeyboardInterrupt):
        run_ev_scan(tmp_path, normalize_first=False, expected_run_id=run_id)
    monkeypatch.undo()

    load_wrapped_board(tmp_path / PRICED_BOARD_FILENAME)
