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
from scrapers.sportsbooks.dk.dk_api import (
    flatten_markets_response,
    flatten_milestone_markets_response,
)
from scrapers.sportsbooks.dk.dk_engine import DraftKingsEngine

NBA = subcategories_for_league("nba")
_EMPTY_TAB = {"markets": [], "selections": []}


def _fixture(name: str) -> dict:
    return json.loads(Path(f"tests/fixtures/{name}").read_text(encoding="utf-8"))


def _open_markets_fixture(name: str) -> dict:
    payload = _fixture(name)
    suspended_ids = {m["id"] for m in payload["markets"] if m.get("isSuspended")}
    return {
        **payload,
        "markets": [m for m in payload["markets"] if m["id"] not in suspended_ids],
        "selections": [s for s in payload["selections"] if s["marketId"] not in suspended_ids],
    }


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
        "scrapers.sportsbooks.dk.dk_engine.httpx.AsyncClient",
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


def _live_capture_edited_to_every_game_started() -> dict:
    slate = _fixture("dk_league_nba_live_events.json")
    for event in slate["events"]:
        event["status"] = "STARTED"
    return slate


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
async def test_live_only_sends_no_pregame_tabs_beside_a_pregame_game(monkeypatch):
    slate = _fixture("dk_league_nba_live_events.json")
    assert "NOT_STARTED" in {event["status"] for event in slate["events"]}
    requested = _patch_league_transport(monkeypatch, slate)

    props = await DraftKingsEngine(markets=["points"], live_only=True).scrape()

    assert set(requested) & _tab_ids(NBA.pregame) == set()
    assert props
    assert all(p["is_live"] for p in props)


@pytest.mark.asyncio
async def test_all_games_live_sends_no_pregame_tab_without_live_only(monkeypatch):
    requested = _patch_league_transport(monkeypatch, _live_capture_edited_to_every_game_started())

    props = await DraftKingsEngine(markets=["points"]).scrape()

    assert set(requested) & _tab_ids(NBA.pregame) == set()
    assert props


@pytest.mark.asyncio
async def test_live_tab_without_an_over_under_twin_is_scraped(monkeypatch):
    live = subcategories_for_league("wnba").live
    assert "reb+ast" not in live.configured_ou
    rungs = _fixture("dk_league_nba_live_points_milestone_16761.json")
    requested = _patch_dk_transport(
        monkeypatch,
        "wnba",
        _fixture("dk_league_nba_live_events.json"),
        {live.configured_milestone["reb+ast"]: rungs},
    )

    props = await DraftKingsEngine(league="wnba", live_only=True).scrape()

    assert _tab_ids(live) <= set(requested)
    assert {(p["market"], p["line_kind"]) for p in props} == {("reb+ast", "milestone")}


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["pregame", "live"])
async def test_league_path_rows_equal_per_game_captures(monkeypatch, phase):
    slate, tabs, per_game, games = _PHASES[phase]
    _patch_league_transport(monkeypatch, slate())
    expected: list[dict] = []
    for event_id in games:
        expected += flatten_markets_response(
            _open_markets_fixture(f"{per_game}_{event_id}.json"),
            event_id=event_id,
            market="points",
            prop_subcategory_id=tabs.ou["points"],
        )
        expected += flatten_milestone_markets_response(
            _open_markets_fixture(f"{per_game}_milestone_{event_id}.json"),
            event_id=event_id,
            market="points",
            prop_subcategory_id=tabs.configured_milestone["points"],
        )

    props = await DraftKingsEngine(markets=["points"]).scrape()

    assert {p["line_kind"] for p in expected} == {"ou", "milestone"}
    assert _row_keys(props) == _row_keys(expected)
    assert {bool(p.get("is_live")) for p in props} == {phase == "live"}
    assert {(p["event_id"], p["game"], p["event_start"], p["league"]) for p in props} == {
        (event_id, game, start, "NBA") for event_id, (game, start) in games.items()
    }


@pytest.mark.asyncio
async def test_scrape_cancelled_during_tab_fetches_leaves_none_running(monkeypatch):
    slate_tab = DK_LEAGUE_SLATES["nba"]["slate_subcategory_id"]
    tab_fetch_started = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        if f"subCategoryId eq '{slate_tab}'" in request.url.params["marketsQuery"]:
            return httpx.Response(200, json=_fixture("dk_league_nba_live_events.json"))
        tab_fetch_started.set()
        await asyncio.Event().wait()

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "scrapers.sportsbooks.dk.dk_engine.httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    scrape = asyncio.create_task(DraftKingsEngine(markets=["points"]).scrape())
    await tab_fetch_started.wait()
    scrape.cancel()

    with pytest.raises(asyncio.CancelledError):
        await scrape

    still_running = [
        task.get_coro()
        for task in asyncio.all_tasks()
        if task is not asyncio.current_task() and not task.done()
    ]
    assert still_running == []
