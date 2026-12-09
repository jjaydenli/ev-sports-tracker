import asyncio
import json
from pathlib import Path

import httpx
import pytest

from config.dk_subcategories import (
    DK_NBA_PREGAME_MILESTONE_STAT_CATEGORIES,
    DK_NBA_PREGAME_STAT_CATEGORIES,
    build_markets_url,
    subcategories_for_league,
)
from scrapers.sportsbooks import dk_api
from scrapers.sportsbooks.block_ledger import BlockLedger
from scrapers.sportsbooks.dk_api import (
    LIVE_EVENT_STATUSES,
    SCRAPABLE_EVENT_STATUSES,
    extract_event_ids,
    fetch_and_flatten_all_for_market,
    fetch_event_subcategory_markets,
    fetch_league_event_ids,
    flatten_markets_response,
    flatten_milestone_markets_response,
    infer_canonical_market_from_dk_label,
    infer_canonical_market_from_dk_payload,
)

FIXTURE_PATH = Path("tests/fixtures/dk_markets_points_34183767.json")
STEALS_OU_FIXTURE_PATH = Path("tests/fixtures/dk_markets_steals_ou_34183767.json")
STEALS_MILESTONE_FIXTURE_PATH = Path(
    "tests/fixtures/dk_markets_steals_milestone_34183767.json"
)
NBA_PREGAME_POINTS_MILESTONE_FIXTURE_PATH = Path(
    "tests/fixtures/dk_markets_nba_pregame_points_milestone_35151198.json"
)
LEAGUE_FIXTURE_PATH = Path("tests/fixtures/dk_league_nba_events.json")
MLB_LEAGUE_WITH_LIVE_FIXTURE_PATH = Path(
    "tests/fixtures/dk_league_mlb_events_with_live.json"
)
EVENT_ID = "34183767"


@pytest.fixture
def points_payload() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def league_payload() -> dict:
    return json.loads(LEAGUE_FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def steals_ou_payload() -> dict:
    return json.loads(STEALS_OU_FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def steals_milestone_payload() -> dict:
    return json.loads(STEALS_MILESTONE_FIXTURE_PATH.read_text(encoding="utf-8"))


def test_flatten_markets_response_produces_one_row_per_player(points_payload):
    props = flatten_markets_response(
        points_payload,
        event_id=EVENT_ID,
        market="points",
        prop_subcategory_id=DK_NBA_PREGAME_STAT_CATEGORIES["points"],
    )

    assert len(props) == 16
    shai = next(prop for prop in props if prop["player"] == "Shai Gilgeous-Alexander")
    assert shai["market"] == "points"
    assert shai["line"] == 29.5
    assert shai["over_odds"] == -111
    assert shai["under_odds"] == -115
    assert shai["is_main_line"] is True
    assert shai["market_id"] == "336952528"
    assert shai["subcategory_id"] == DK_NBA_PREGAME_STAT_CATEGORIES["points"]
    assert shai["line_kind"] == "ou"


@pytest.mark.parametrize(
    ("label", "market"),
    [
        ("Shai Gilgeous-Alexander Points O/U", "points"),
        ("Alex Caruso Steals", "steals"),
        ("Pts + Reb + Ast O/U", "pra"),
        ("Pts + Ast O/U", "pts+ast"),
        ("Steals + Blocks O/U", "stl+blk"),
        ("Luis Arraez Hits O/U", "hits"),
        ("Casey Schmitt Total Bases O/U", "total_bases"),
        ("Connor Prielipp Hits Allowed O/U", "hits_allowed"),
        ("Connor Prielipp Strikeouts Thrown O/U", "pitching_strikeouts"),
        ("Byron Buxton RBIs O/U", "rbi"),
        ("Connor Prielipp Hits + Walks + Earned Runs O/U", "h+bb+er"),
        ("XBH Milestones", "xbh"),
        ("Hits, Runs, Stolen Bases Milestones", "h+r+sb"),
        ("Hits, Stolen Bases Milestones", "h+sb"),
        ("Hits, Walks, Stolen Bases Milestones", "h+bb+sb"),
        ("Runs + RBIs Milestones", "r+rbi"),
    ],
)
def test_infer_canonical_market_from_dk_label(label, market):
    assert infer_canonical_market_from_dk_label(label) == market


def test_infer_canonical_market_from_payload_falls_back_to_market_name(
    steals_milestone_payload,
):
    assert infer_canonical_market_from_dk_payload(steals_milestone_payload) == "steals"


def test_nba_pregame_points_milestone_capture_matches_config_and_flattens():
    payload = json.loads(
        NBA_PREGAME_POINTS_MILESTONE_FIXTURE_PATH.read_text(encoding="utf-8")
    )
    points_id = subcategories_for_league("nba").pregame.milestone["points"]
    assert {m["subcategoryId"] for m in payload["markets"]} == {points_id}

    props = flatten_milestone_markets_response(
        payload,
        event_id="35151198",
        market="points",
        prop_subcategory_id=points_id,
    )
    assert len(props) == 127

    harper = [p for p in props if p["player"] == "Dylan Harper"]
    assert {(p["milestone_threshold"], p["line"]) for p in harper} == {
        (10, 9.5),
        (12, 11.5),
        (15, 14.5),
        (18, 17.5),
        (20, 19.5),
        (25, 24.5),
        (30, 29.5),
        (35, 34.5),
    }
    assert all(p["under_odds"] is None for p in harper)
    twenty_plus = next(p for p in harper if p["milestone_threshold"] == 20)
    assert twenty_plus["over_odds"] == 143


def test_flatten_markets_response_uses_market_key_directly(points_payload):
    props = flatten_markets_response(
        points_payload,
        event_id=EVENT_ID,
        market="pts+reb",
        prop_subcategory_id=DK_NBA_PREGAME_STAT_CATEGORIES["pts+reb"],
    )

    assert props
    assert props[0]["market"] == "pts+reb"
    assert props[0]["subcategory_id"] == DK_NBA_PREGAME_STAT_CATEGORIES["pts+reb"]


@pytest.mark.asyncio
async def test_fetch_event_subcategory_markets_does_not_retry_non_transient_error():
    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(404, request=request, text="not found")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        result = await fetch_event_subcategory_markets(
            client, EVENT_ID, DK_NBA_PREGAME_STAT_CATEGORIES["points"]
        )

    assert result is None
    assert attempts == 1


@pytest.mark.asyncio
async def test_fetch_event_subcategory_markets_retries_transient_403(points_payload):
    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(403, request=request, text="blocked")
        return httpx.Response(200, json=points_payload, request=request)

    transport = httpx.MockTransport(handler)
    ledger = BlockLedger()
    async with httpx.AsyncClient(
        transport=transport, event_hooks={"response": [ledger.record]}
    ) as client:
        result = await fetch_event_subcategory_markets(
            client, EVENT_ID, DK_NBA_PREGAME_STAT_CATEGORIES["points"]
        )

    assert result == points_payload
    assert attempts == 2
    # Served on retry: one request, not a block.
    assert (ledger.requests, ledger.blocked) == (1, 0)


@pytest.mark.asyncio
async def test_fetch_league_event_ids(league_payload):
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=league_payload, request=request)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        event_ids = await fetch_league_event_ids(client, league="nba")

    assert event_ids == ["34183767"]


@pytest.mark.asyncio
async def test_fetch_and_flatten_all_for_market_merges_ou_and_milestone(
    steals_ou_payload, steals_milestone_payload
):
    ou_url = build_markets_url(EVENT_ID, DK_NBA_PREGAME_STAT_CATEGORIES["steals"])
    ms_url = build_markets_url(EVENT_ID, DK_NBA_PREGAME_MILESTONE_STAT_CATEGORIES["steals"])

    async def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == ou_url:
            return httpx.Response(200, json=steals_ou_payload, request=request)
        if str(request.url) == ms_url:
            return httpx.Response(200, json=steals_milestone_payload, request=request)
        return httpx.Response(404, request=request)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        props = await fetch_and_flatten_all_for_market(client, EVENT_ID, "steals")

    assert len(props) == 5
    kinds = {p["line_kind"] for p in props}
    assert kinds == {"ou", "milestone"}


def test_extract_event_ids_mlb_live_fixture():
    payload = json.loads(MLB_LEAGUE_WITH_LIVE_FIXTURE_PATH.read_text(encoding="utf-8"))
    pregame = extract_event_ids(payload)
    live = extract_event_ids(payload, statuses=LIVE_EVENT_STATUSES)
    combined = extract_event_ids(
        payload, statuses=SCRAPABLE_EVENT_STATUSES | LIVE_EVENT_STATUSES
    )
    assert pregame == ["34267452"]
    assert live == ["34267999"]
    assert set(combined) == {"34267452", "34267999"}


def test_extract_event_ids_started_status():
    payload = {
        "events": [
            {"id": "100", "status": "NOT_STARTED"},
            {"id": "400", "status": "STARTED"},
        ]
    }
    result = extract_event_ids(payload, statuses=LIVE_EVENT_STATUSES)
    assert result == ["400"]


def test_fetch_event_subcategory_markets_survives_separate_asyncio_runs(
    points_payload, monkeypatch
):
    """pipeline_runner calls asyncio.run once per league; sem must rebind."""
    monkeypatch.setenv("DK_MARKETS_MAX_CONCURRENT", "1")
    monkeypatch.setattr(dk_api, "_DK_MARKETS_HTTP_SEM", None)

    async def fetch_two_at_once() -> list[dict | None]:
        async def handler(request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0)
            return httpx.Response(200, json=points_payload, request=request)

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return await asyncio.gather(
                *(
                    fetch_event_subcategory_markets(
                        client, EVENT_ID, DK_NBA_PREGAME_STAT_CATEGORIES["points"]
                    )
                    for _ in range(2)
                )
            )

    first = asyncio.run(fetch_two_at_once())
    second = asyncio.run(fetch_two_at_once())
    assert first == [points_payload, points_payload]
    assert second == [points_payload, points_payload]
