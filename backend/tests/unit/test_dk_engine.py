import asyncio
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import httpx
import pytest

from config.dk_subcategories import (
    DK_LEAGUE_SLATES,
    PropTabs,
    subcategories_for_league,
)
from scrapers.sportsbooks.dk_api import (
    LIVE_EVENT_STATUSES,
    flatten_markets_response,
    flatten_milestone_markets_response,
)
from scrapers.sportsbooks.dk_engine import DraftKingsEngine

NBA = subcategories_for_league("nba")
MLB = subcategories_for_league("mlb")
MLB_EVENT_ID = "34267452"
_EMPTY_TAB = {"markets": [], "selections": []}


def _fixture(name: str) -> dict:
    return json.loads(Path(f"tests/fixtures/{name}").read_text(encoding="utf-8"))


def _tab_ids(tabs: PropTabs) -> set[str]:
    return set(tabs.configured_ou.values()) | set(tabs.configured_milestone.values())


def _patch_dk_transport(monkeypatch, league: str, slate: dict, tabs: dict[str, dict]) -> list[str]:
    requested: list[str] = []
    slate_tab = DK_LEAGUE_SLATES[league]["slate_subcategory_id"]

    def handler(request: httpx.Request) -> httpx.Response:
        query = request.url.params["marketsQuery"]
        tab = re.search(r"subCategoryId eq '(\d+)'", query).group(1)
        requested.append(tab)
        if tab == slate_tab:
            return httpx.Response(200, json=slate)
        return httpx.Response(200, json=tabs.get(tab, _EMPTY_TAB))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "scrapers.sportsbooks.dk_engine.httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    return requested


def _nba_points_league_tabs() -> dict[str, dict]:
    return {
        NBA.pregame.ou["points"]: _fixture("dk_league_nba_points_12488.json"),
        NBA.pregame.configured_milestone["points"]: _fixture(
            "dk_league_nba_points_milestone_16477.json"
        ),
        NBA.live.ou["points"]: _fixture("dk_league_nba_live_points_16413.json"),
        NBA.live.configured_milestone["points"]: _fixture(
            "dk_league_nba_live_points_milestone_16761.json"
        ),
    }


def _capture_events_with_one_edited_to_started() -> dict:
    slate = _fixture("dk_league_nba_points_12488.json")
    for event in slate["events"]:
        if event["id"] == "35206248":
            event["status"] = "STARTED"
    return {"events": slate["events"], "markets": [], "selections": []}


def _patch_league_transport(monkeypatch, slate: dict | None = None) -> list[str]:
    return _patch_dk_transport(
        monkeypatch,
        "nba",
        slate or _capture_events_with_one_edited_to_started(),
        _nba_points_league_tabs(),
    )


class _Phase(NamedTuple):
    slate: Callable[[], dict]
    tabs_its_games_take: PropTabs
    per_game_capture_prefix: str
    matchup_and_start_by_game: dict[str, tuple[str, str]]


_PHASES = {
    "pregame": _Phase(
        _capture_events_with_one_edited_to_started,
        NBA.pregame,
        "dk_markets_points",
        {
            "35206237": ("GS@TOR", "2026-12-19T00:10:00.0000000Z"),
            "35206238": ("NY@WAS", "2026-12-19T00:10:00.0000000Z"),
        },
    ),
    "live": _Phase(
        lambda: _fixture("dk_league_nba_live_events.json"),
        NBA.live,
        "dk_markets_live_points",
        {
            "35206236": ("OKC@CHA", "2026-12-19T00:10:18.0000000Z"),
            "35206237": ("GS@TOR", "2026-12-19T00:12:58.0000000Z"),
            "35206238": ("NY@WAS", "2026-12-19T00:10:58.0000000Z"),
        },
    ),
}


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


@pytest.mark.asyncio
async def test_scrape_rejects_unknown_markets(monkeypatch):
    _patch_league_transport(monkeypatch)
    engine = DraftKingsEngine(markets=["points", "unknown-stat"])
    assert await engine.scrape() == []


@pytest.mark.asyncio
async def test_mlb_pregame_rows_come_from_league_tab_beside_a_live_game(monkeypatch):
    _patch_dk_transport(
        monkeypatch,
        "mlb",
        _fixture("dk_league_mlb_events_with_live.json"),
        {MLB.pregame.ou["hits"]: _fixture("dk_markets_mlb_hits.json")},
    )

    props = await DraftKingsEngine(markets=["hits"], league="mlb").scrape()

    assert len(props) == 18
    assert {p["event_id"] for p in props} == {MLB_EVENT_ID}
    assert not any(p.get("is_live") for p in props)


@pytest.mark.asyncio
async def test_live_only_sends_slate_and_live_tabs_no_pregame_tabs(monkeypatch):
    requested = _patch_league_transport(monkeypatch, _fixture("dk_league_nba_live_events.json"))

    props = await DraftKingsEngine(markets=["points"], live_only=True).scrape()

    assert set(requested) & _tab_ids(NBA.pregame) == set()
    assert props
    assert all(p["is_live"] for p in props)


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["pregame", "live"])
async def test_league_path_rows_equal_per_game_captures(monkeypatch, phase):
    slate, tabs, per_game, games = _PHASES[phase]
    _patch_league_transport(monkeypatch, slate())
    expected: list[dict] = []
    for event_id in games:
        expected += flatten_markets_response(
            _fixture(f"{per_game}_{event_id}.json"),
            event_id=event_id,
            market="points",
            prop_subcategory_id=tabs.ou["points"],
        )
        expected += flatten_milestone_markets_response(
            _fixture(f"{per_game}_milestone_{event_id}.json"),
            event_id=event_id,
            market="points",
            prop_subcategory_id=tabs.configured_milestone["points"],
        )

    props = await DraftKingsEngine(markets=["points"]).scrape()

    rows = [p for p in props if p["event_id"] in games]
    assert {p["line_kind"] for p in expected} == {"ou", "milestone"}
    assert _row_keys(rows) == _row_keys(expected)
    assert {bool(p.get("is_live")) for p in rows} == {phase == "live"}
    assert {(p["event_id"], p["game"], p["event_start"]) for p in rows} == {
        (event_id, game, start) for event_id, (game, start) in games.items()
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["pregame", "live"])
async def test_slate_status_decides_which_tabs_a_game_takes(monkeypatch, phase):
    slate = _PHASES[phase].slate()
    slate_ids = {e["id"] for e in slate["events"]}
    live_ids = {e["id"] for e in slate["events"] if e["status"] in LIVE_EVENT_STATUSES}
    live_tabs = _tab_ids(NBA.live)
    games_in_other_phase_tab = {
        market["eventId"]
        for tab, payload in _nba_points_league_tabs().items()
        for market in payload["markets"]
        if market["eventId"] in slate_ids and (market["eventId"] in live_ids) != (tab in live_tabs)
    }
    _patch_league_transport(monkeypatch, slate)

    props = await DraftKingsEngine(markets=["points"]).scrape()

    assert games_in_other_phase_tab
    assert props
    for p in props:
        is_live_game = p["event_id"] in live_ids
        assert (p["subcategory_id"] in live_tabs, bool(p.get("is_live"))) == (
            is_live_game,
            is_live_game,
        ), p["event_id"]


def _capture_events_edited_to_empty() -> dict:
    slate = _capture_events_with_one_edited_to_started()
    slate["events"] = []
    return slate


@pytest.mark.asyncio
async def test_empty_slate_emits_no_league_tab_rows(monkeypatch):
    _patch_league_transport(monkeypatch, slate=_capture_events_edited_to_empty())
    league_tab_has_rows = bool(_nba_points_league_tabs()[NBA.pregame.ou["points"]]["markets"])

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
