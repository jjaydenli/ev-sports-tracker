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


@pytest.fixture
def mock_standard_and_promo_payload():
    """
    Provides a static, mocked Dabble JSON payload.
    Contains one standard two-way prop, one Lightning prop, and one Shield prop.
    """
    return {
        "markets": [
            {"id": "m_points", "status": "open", "isDfsAllowed": True, "resultingType": "points"},
            {"id": "m_assists", "status": "open", "isDfsAllowed": True, "resultingType": "assists"},
            {"id": "m_rebounds", "status": "open", "isDfsAllowed": True, "resultingType": "rebounds"},
        ],
        "prices": [
            {"selectionId": "sel_s_over", "marketId": "m_points", "price": 1.82},
            {"selectionId": "sel_s_under", "marketId": "m_points", "price": 1.82},
            {"selectionId": "sel_l_over", "marketId": "m_assists", "price": 2.50},
            {"selectionId": "sel_sh_over", "marketId": "m_rebounds", "price": 1.65},
        ],
        "playerProps": [
            {
                "playerName": "Standard Player",
                "marketId": "m_points",
                "selectionId": "sel_s_over",
                "value": 20.5,
                "lineType": "over",
            },
            {
                "playerName": "Standard Player",
                "marketId": "m_points",
                "selectionId": "sel_s_under",
                "value": 20.5,
                "lineType": "under",
            },
            {
                "playerName": "Lightning Player",
                "marketId": "m_assists",
                "selectionId": "sel_l_over",
                "value": 5.5,
                "lineType": "over",
            },
            {
                "playerName": "Shield Player",
                "marketId": "m_rebounds",
                "selectionId": "sel_sh_over",
                "value": 10.5,
                "lineType": "over",
            },
        ],
    }
