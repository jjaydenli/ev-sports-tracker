import asyncio
import json
from pathlib import Path

import httpx
import pytest

from config.dk_subcategories import (
    DK_NBA_PREGAME_STAT_CATEGORIES,
    subcategories_for_league,
)
from scrapers.sportsbooks.block_ledger import BlockLedger
from scrapers.sportsbooks.dk import dk_api
from scrapers.sportsbooks.dk.dk_api import (
    LIVE_EVENT_STATUSES,
    SCRAPABLE_EVENT_STATUSES,
    extract_event_ids,
    fetch_event_subcategory_markets,
    fetch_league_events,
    flatten_markets_response,
    flatten_milestone_markets_response,
    infer_canonical_market_from_dk_label,
    infer_canonical_market_from_dk_payload,
    split_markets_by_event,
)

FIXTURE_PATH = Path("tests/fixtures/dk_markets_points_34183767.json")
NBA_PREGAME_POINTS_MILESTONE_FIXTURE_PATH = Path(
    "tests/fixtures/dk_markets_nba_pregame_points_milestone_35151198.json"
)
MLB_LEAGUE_WITH_LIVE_FIXTURE_PATH = Path(
    "tests/fixtures/dk_league_mlb_events_with_live.json"
)
NBA_LIVE_POINTS_MILESTONE_LEAGUE_FIXTURE_PATH = Path(
    "tests/fixtures/dk_league_nba_live_points_milestone_16761.json"
)
EVENT_ID = "34183767"


@pytest.fixture
def points_payload() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def points_milestone_payload() -> dict:
    return json.loads(NBA_PREGAME_POINTS_MILESTONE_FIXTURE_PATH.read_text(encoding="utf-8"))


def _points_ou_rows(payload: dict) -> list[dict]:
    return flatten_markets_response(
        payload,
        event_id=EVENT_ID,
        market="points",
        prop_subcategory_id=DK_NBA_PREGAME_STAT_CATEGORIES["points"],
    )


def _points_milestone_rows(payload: dict) -> list[dict]:
    return flatten_milestone_markets_response(
        payload,
        event_id="35151198",
        market="points",
        prop_subcategory_id=subcategories_for_league("nba").pregame.milestone["points"],
    )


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
    points_milestone_payload,
):
    for market in points_milestone_payload["markets"]:
        del market["marketType"]
    assert infer_canonical_market_from_dk_payload(points_milestone_payload) == "points"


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


def test_suspended_market_gives_no_rows_and_open_markets_keep_theirs():
    payload = json.loads(
        NBA_LIVE_POINTS_MILESTONE_LEAGUE_FIXTURE_PATH.read_text(encoding="utf-8")
    )
    grant_williams_market_id = "398747120"
    open_rungs = {
        (selection["marketId"], selection["milestoneValue"])
        for selection in payload["selections"]
        if selection["marketId"] != grant_williams_market_id
    }

    rows = [
        row
        for event_id, event_payload in split_markets_by_event(payload).items()
        for row in flatten_milestone_markets_response(
            event_payload,
            event_id=event_id,
            market="points",
            prop_subcategory_id="16761",
        )
    ]

    assert "Grant Williams" not in {row["player"] for row in rows}
    assert {(row["market_id"], row["milestone_threshold"]) for row in rows} == open_rungs


@pytest.mark.parametrize(
    ("capture", "flatten"),
    [
        (FIXTURE_PATH, _points_ou_rows),
        (NBA_PREGAME_POINTS_MILESTONE_FIXTURE_PATH, _points_milestone_rows),
    ],
    ids=["ou", "milestone"],
)
def test_market_listed_twice_under_two_ids_gives_each_line_once(capture, flatten):
    payload = json.loads(capture.read_text(encoding="utf-8"))
    captured_rows = flatten(payload)
    listed_market = payload["markets"][0]
    repeat_id = f"{listed_market['id']}-repeat"
    repeated_selections = [
        {**selection, "marketId": repeat_id}
        for selection in payload["selections"]
        if selection["marketId"] == listed_market["id"]
    ]
    assert repeated_selections
    payload["markets"].append({**listed_market, "id": repeat_id})
    payload["selections"].extend(repeated_selections)

    assert flatten(payload) == captured_rows


def test_alternate_line_gets_its_own_row_beside_the_main_line(points_payload):
    main_line, alternate_line = 29.5, 31.5
    shai_market_id = "336952528"
    points_payload["selections"].extend(
        {**selection, "points": alternate_line, "tags": []}
        for selection in list(points_payload["selections"])
        if selection["marketId"] == shai_market_id
    )

    rows = _points_ou_rows(points_payload)

    assert {
        row["line"]: row["is_main_line"] for row in rows if row["market_id"] == shai_market_id
    } == {main_line: True, alternate_line: False}


def test_over_under_rows_survive_a_milestone_selection_listed_first(
    points_payload, points_milestone_payload
):
    captured_rows = _points_ou_rows(points_payload)
    points_payload["selections"].insert(0, points_milestone_payload["selections"][0])

    assert _points_ou_rows(points_payload) == captured_rows


def test_over_under_side_is_read_from_the_label_without_an_outcome_type(points_payload):
    captured_rows = _points_ou_rows(points_payload)
    for selection in points_payload["selections"]:
        del selection["outcomeType"]

    assert _points_ou_rows(points_payload) == captured_rows


def test_milestone_threshold_is_read_from_points_when_the_label_has_no_plus(
    points_milestone_payload,
):
    captured_rows = _points_milestone_rows(points_milestone_payload)
    for selection in points_milestone_payload["selections"]:
        threshold = selection["label"].removesuffix("+")
        selection.update(label=f"{threshold} or more", points=float(threshold))

    assert _points_milestone_rows(points_milestone_payload) == captured_rows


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


def test_extract_event_ids_lists_a_repeated_event_once():
    payload = json.loads(MLB_LEAGUE_WITH_LIVE_FIXTURE_PATH.read_text(encoding="utf-8"))
    payload["events"] *= 2
    assert extract_event_ids(payload) == ["34267452"]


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


@pytest.mark.asyncio
async def test_rate_limited_slate_served_on_retry_is_not_a_block(monkeypatch):
    slate = json.loads(Path("tests/fixtures/dk_league_nba_events.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(dk_api, "DK_MARKETS_RETRY_DELAYS_SEC", (0, 0, 0, 0))
    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, request=request, text="rate limited")
        return httpx.Response(200, json=slate, request=request)

    ledger = BlockLedger()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), event_hooks={"response": [ledger.record]}
    ) as client:
        result = await fetch_league_events(client, "nba")

    assert attempts == 2
    assert (ledger.requests, ledger.blocked) == (1, 0)
    assert result is not None
    assert [e["id"] for e in result["events"]] == [e["id"] for e in slate["events"]]
