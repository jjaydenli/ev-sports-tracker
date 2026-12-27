"""Shared fixtures and mock HTTP responses."""

import json
from pathlib import Path

import pytest
from loguru import logger

from core.engine import find_ev_opportunities

_SCENARIO_DIR = Path(__file__).resolve().parent / "fixtures" / "scenarios"


def _logged_messages(level: str):
    messages: list[str] = []
    sink_id = logger.add(
        lambda message: messages.append(message.record["message"]),
        filter=lambda record: record["level"].name == level,
    )
    yield messages
    logger.remove(sink_id)


@pytest.fixture
def warnings():
    yield from _logged_messages("WARNING")


@pytest.fixture
def errors():
    yield from _logged_messages("ERROR")


@pytest.fixture
def s1_ev_rows() -> list[dict]:
    """Real engine rows from the S1 scenario board (one DK O/U match, over is +EV)."""
    scenario = json.loads((_SCENARIO_DIR / "s1_clean_single_book_ou.json").read_text())
    return find_ev_opportunities(
        scenario["betr_props"],
        scenario["dk_props"],
        fanduel_props=scenario.get("fd_props"),
        espn_props=scenario.get("espn_props"),
    )
