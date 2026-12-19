import asyncio
import json
import re
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from config.api_headers import DK_LEAGUE_EVENTS_URL
from config.dk_subcategories import (
    DK_LEAGUE_SLATES,
    DK_MLB_LIVE_STAT_CATEGORIES,
    DK_MLB_PREGAME_STAT_CATEGORIES,
    DK_NBA_PREGAME_STAT_CATEGORIES,
    DK_SUBCATEGORIES,
    subcategories_for_league,
)
from scrapers.sportsbooks.dk_api import (
    flatten_markets_response,
    flatten_milestone_markets_response,
)
from scrapers.sportsbooks.dk_engine import (
    DraftKingsEngine,
    extract_event_id_from_url,
    parse_event_ids,
)


def _patch_mlb_live_ou(monkeypatch, live_ou):
    """Swap the MLB live O/U map in the registry (frozen record -> full replace)."""
    base = DK_SUBCATEGORIES["mlb"]
    patched = replace(base, live=replace(base.live, ou=live_ou))
    monkeypatch.setitem(DK_SUBCATEGORIES, "mlb", patched)

FIXTURE_PATH = Path("tests/fixtures/dk_markets_points_34183767.json")
MLB_HITS_FIXTURE_PATH = Path("tests/fixtures/dk_markets_mlb_hits.json")
MLB_LEAGUE_WITH_LIVE_FIXTURE_PATH = Path(
    "tests/fixtures/dk_league_mlb_events_with_live.json"
)
EVENT_ID = "34183767"
MLB_EVENT_ID = "34267452"
MLB_LIVE_EVENT_ID = "34267999"


def _mlb_league_hits_rows(hits_payload: dict, recorded: list[dict] | None = None):
    async def mock_league_markets(client, league, markets, **kwargs):
        if recorded is not None:
            recorded.append(kwargs)
        return flatten_markets_response(
            hits_payload,
            event_id=MLB_EVENT_ID,
            market="hits",
            prop_subcategory_id=DK_MLB_PREGAME_STAT_CATEGORIES["hits"],
        )

    return mock_league_markets


@pytest.fixture
def points_payload() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_extract_event_id_from_url():
    url = (
        "https://sportsbook.draftkings.com/event/tor-raptors-%40-cle-cavaliers/"
        "34058465?category=all-odds&subcategory=points"
    )
    assert extract_event_id_from_url(url) == "34058465"


def test_parse_event_ids_deduplicates_and_prefers_explicit_ids():
    urls = [
        "https://sportsbook.draftkings.com/event/game-a/34058465",
        "https://sportsbook.draftkings.com/event/game-b/34058465",
    ]
    assert parse_event_ids(event_ids=["34183767"], game_urls=urls) == [
        "34183767",
        "34058465",
    ]


@pytest.fixture
def mock_dk_warm_up(monkeypatch):
    async def _noop_warm_up(client, league="nba"):
        return None

    monkeypatch.setattr(
        "scrapers.sportsbooks.dk_engine.warm_up_dk_session",
        _noop_warm_up,
    )


@pytest.mark.asyncio
async def test_scrape_fetches_configured_markets(
    points_payload, monkeypatch, mock_dk_warm_up
):
    async def mock_fetch(
        client: httpx.AsyncClient, event_id: str, market: str
    ) -> list[dict]:
        if market != "points":
            return []
        return flatten_markets_response(
            points_payload,
            event_id=event_id,
            market=market,
            prop_subcategory_id=DK_NBA_PREGAME_STAT_CATEGORIES[market],
        )

    async def mock_event_markets(
        client: httpx.AsyncClient,
        event_id: str,
        markets: list[str] | None = None,
        **kwargs,
    ) -> list[dict]:
        if event_id != EVENT_ID:
            return []
        return await mock_fetch(client, event_id, "points")

    monkeypatch.setattr(
        "scrapers.sportsbooks.dk_engine.fetch_event_all_markets",
        mock_event_markets,
    )

    engine = DraftKingsEngine(event_ids=[EVENT_ID], markets=["points"])
    props = await engine.scrape()

    assert len(props) == 16
    assert props[0]["market"] == "points"
    assert props[0]["league"] == "NBA"


@pytest.mark.asyncio
async def test_scrape_rejects_unknown_markets(monkeypatch):
    _patch_league_transport(monkeypatch)
    engine = DraftKingsEngine(markets=["points", "unknown-stat"])
    assert await engine.scrape() == []


@pytest.mark.asyncio
async def test_scrape_mlb_discovers_pregame_and_live_from_slate(
    monkeypatch, mock_dk_warm_up
):
    slate = json.loads(MLB_LEAGUE_WITH_LIVE_FIXTURE_PATH.read_text(encoding="utf-8"))
    hits_payload = json.loads(MLB_HITS_FIXTURE_PATH.read_text(encoding="utf-8"))
    fetched_event_ids: list[str] = []

    async def mock_league(client, league="nba"):
        if league.lower() == "mlb":
            return slate
        return None

    async def mock_event_markets(client, event_id, markets=None, **kwargs):
        fetched_event_ids.append(event_id)
        return []

    monkeypatch.setattr(
        "scrapers.sportsbooks.dk_engine.fetch_league_events",
        mock_league,
    )
    monkeypatch.setattr(
        "scrapers.sportsbooks.dk_engine.fetch_event_all_markets",
        mock_event_markets,
    )
    monkeypatch.setattr(
        "scrapers.sportsbooks.dk_engine.fetch_league_all_markets",
        _mlb_league_hits_rows(hits_payload),
    )
    _patch_mlb_live_ou(monkeypatch, dict.fromkeys(DK_MLB_LIVE_STAT_CATEGORIES, None))

    engine = DraftKingsEngine(markets=["hits"], league="mlb")
    props = await engine.scrape()

    assert fetched_event_ids == []
    assert len(props) == 18
    assert all(not p.get("is_live") for p in props)


@pytest.mark.asyncio
async def test_live_only_fetches_only_live_games_and_no_league_tabs(
    monkeypatch, mock_dk_warm_up
):
    slate = json.loads(MLB_LEAGUE_WITH_LIVE_FIXTURE_PATH.read_text(encoding="utf-8"))
    hits_payload = json.loads(MLB_HITS_FIXTURE_PATH.read_text(encoding="utf-8"))
    fetched_event_ids: list[str] = []

    async def mock_league(client, league="nba"):
        return slate if league.lower() == "mlb" else None

    async def mock_event_markets(client, event_id, markets=None, **kwargs):
        fetched_event_ids.append(event_id)
        return flatten_markets_response(
            hits_payload,
            event_id=event_id,
            market="hits",
            prop_subcategory_id=DK_MLB_PREGAME_STAT_CATEGORIES["hits"],
        )

    _patch_mlb_live_ou(
        monkeypatch,
        {**DK_MLB_LIVE_STAT_CATEGORIES, "hits": DK_MLB_PREGAME_STAT_CATEGORIES["hits"]},
    )
    monkeypatch.setattr("scrapers.sportsbooks.dk_engine.fetch_league_events", mock_league)
    monkeypatch.setattr(
        "scrapers.sportsbooks.dk_engine.fetch_event_all_markets", mock_event_markets
    )
    league_calls: list[dict] = []
    monkeypatch.setattr(
        "scrapers.sportsbooks.dk_engine.fetch_league_all_markets",
        _mlb_league_hits_rows(hits_payload, league_calls),
    )

    props = await DraftKingsEngine(markets=["hits"], league="mlb", live_only=True).scrape()

    assert fetched_event_ids == [MLB_LIVE_EVENT_ID]
    assert league_calls == []
    assert props, "expected live props"
    assert all(p["is_live"] for p in props)


NBA = subcategories_for_league("nba")
LEAGUE_PREGAME_GAMES = ("35206237", "35206238")
LEAGUE_LIVE_GAME = "35206248"
CAPTURE_GAMES = {"35206237": "GS@TOR", "35206238": "NY@WAS"}
CAPTURE_START_UTC = "2026-12-19T00:10:00.0000000Z"
_EMPTY_TAB = {"markets": [], "selections": []}


def _fixture(name: str) -> dict:
    return json.loads(Path(f"tests/fixtures/{name}").read_text(encoding="utf-8"))


def _league_tab_fixtures() -> dict[str, dict]:
    return {
        NBA.pregame.ou["points"]: _fixture("dk_league_nba_points_12488.json"),
        NBA.pregame.configured_milestone["points"]: _fixture(
            "dk_league_nba_points_milestone_16477.json"
        ),
    }


def _capture_events_with_one_edited_to_started() -> dict:
    slate = _fixture("dk_league_nba_points_12488.json")
    for event in slate["events"]:
        if event["id"] == LEAGUE_LIVE_GAME:
            event["status"] = "STARTED"
    return {"events": slate["events"], "markets": [], "selections": []}


def _row_keys(rows: list[dict]) -> list[tuple]:
    return sorted(
        (
            r["event_id"],
            r["player"],
            r["market"],
            r["line"],
            r["line_kind"],
            r["over_odds"],
            r["under_odds"],
        )
        for r in rows
    )


def _patch_league_transport(monkeypatch, slate: dict | None = None) -> None:
    league_tabs = _league_tab_fixtures()
    slate = slate or _capture_events_with_one_edited_to_started()
    slate_tab = DK_LEAGUE_SLATES["nba"]["slate_subcategory_id"]
    live_points_tab = NBA.live.ou["points"]

    def handler(request: httpx.Request) -> httpx.Response:
        query = request.url.params["marketsQuery"]
        tab = re.search(r"subCategoryId eq '(\d+)'", query).group(1)
        if str(request.url).startswith(DK_LEAGUE_EVENTS_URL):
            if tab == slate_tab:
                return httpx.Response(200, json=slate)
            return httpx.Response(200, json=league_tabs.get(tab, _EMPTY_TAB))
        event_id = re.search(r"eventId eq '(\d+)'", query).group(1)
        if event_id == LEAGUE_LIVE_GAME and tab == live_points_tab:
            pregame_capture_as_live_tab = _fixture(f"dk_markets_points_{LEAGUE_LIVE_GAME}.json")
            return httpx.Response(200, json=pregame_capture_as_live_tab)
        return httpx.Response(200, json=_EMPTY_TAB)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "scrapers.sportsbooks.dk_engine.httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )


@pytest.mark.asyncio
async def test_league_path_rows_equal_per_game_captures(monkeypatch):
    _patch_league_transport(monkeypatch)
    ou_tab = NBA.pregame.ou["points"]
    milestone_tab = NBA.pregame.configured_milestone["points"]
    expected: list[dict] = []
    for event_id in LEAGUE_PREGAME_GAMES:
        expected += flatten_markets_response(
            _fixture(f"dk_markets_points_{event_id}.json"),
            event_id=event_id,
            market="points",
            prop_subcategory_id=ou_tab,
        )
        expected += flatten_milestone_markets_response(
            _fixture(f"dk_markets_points_milestone_{event_id}.json"),
            event_id=event_id,
            market="points",
            prop_subcategory_id=milestone_tab,
        )

    props = await DraftKingsEngine(markets=["points"]).scrape()

    pregame = [p for p in props if p["event_id"] in LEAGUE_PREGAME_GAMES]
    assert {p["line_kind"] for p in expected} == {"ou", "milestone"}
    assert _row_keys(pregame) == _row_keys(expected)
    assert not any(p.get("is_live") for p in pregame)
    assert {(p["event_id"], p["game"], p["event_start"]) for p in pregame} == {
        (event_id, game, CAPTURE_START_UTC) for event_id, game in CAPTURE_GAMES.items()
    }


@pytest.mark.asyncio
async def test_slate_live_game_takes_per_game_rows_not_league_rows(monkeypatch):
    _patch_league_transport(monkeypatch)
    league_has_live_game = any(
        m["eventId"] == LEAGUE_LIVE_GAME
        for m in _league_tab_fixtures()[NBA.pregame.ou["points"]]["markets"]
    )
    expected = flatten_markets_response(
        _fixture(f"dk_markets_points_{LEAGUE_LIVE_GAME}.json"),
        event_id=LEAGUE_LIVE_GAME,
        market="points",
        prop_subcategory_id=NBA.live.ou["points"],
    )

    props = await DraftKingsEngine(markets=["points"]).scrape()

    live = [p for p in props if p["event_id"] == LEAGUE_LIVE_GAME]
    assert league_has_live_game
    assert expected
    assert all(p.get("is_live") for p in live)
    assert _row_keys(live) == _row_keys(expected)


def _capture_events_edited_to_empty() -> dict:
    slate = _capture_events_with_one_edited_to_started()
    slate["events"] = []
    return slate


@pytest.mark.asyncio
async def test_empty_slate_emits_no_league_tab_rows(monkeypatch):
    _patch_league_transport(monkeypatch, slate=_capture_events_edited_to_empty())
    league_tab_has_rows = bool(_league_tab_fixtures()[NBA.pregame.ou["points"]]["markets"])

    props = await DraftKingsEngine(markets=["points"]).scrape()

    assert league_tab_has_rows
    assert props == []


@pytest.mark.asyncio
async def test_slate_failure_leaves_no_tab_fetch_running(monkeypatch):
    tab_fetch_started = asyncio.Event()

    async def tabs_that_never_finish(*args, **kwargs):
        tab_fetch_started.set()
        await asyncio.Event().wait()

    async def slate_raises(client, league):
        await tab_fetch_started.wait()
        raise httpx.ConnectError("slate refused")

    monkeypatch.setattr(
        "scrapers.sportsbooks.dk_engine.fetch_league_all_markets", tabs_that_never_finish
    )
    monkeypatch.setattr("scrapers.sportsbooks.dk_engine.fetch_league_events", slate_raises)

    with pytest.raises(httpx.ConnectError):
        await DraftKingsEngine(markets=["points"]).scrape()

    still_running = [
        task.get_coro()
        for task in asyncio.all_tasks()
        if task is not asyncio.current_task() and not task.done()
    ]
    assert still_running == []
