import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from config.espn_markets import default_scrape_markets_for_league
from config.espn_queries import ESPN_APP_VERSION
from scrapers.sportsbooks.espn_api import count_espn_line_rows
from scrapers.sportsbooks.espn_engine import ESPNEngine

FIX = Path("tests/fixtures")
PITCHER_DRAWER = FIX / "espn_drawer_pitcher_strikeouts.json"
EVENT_ID = "0d4827b4-814e-4761-8f15-73d0c62f5e33"
LIVE_EVENT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
FINAL_EVENT_ID = "ffffffff-0000-1111-2222-333333333333"
ENGINE = "scrapers.sportsbooks.espn_engine."


def _game(event_id: str, status: str, game: str, start_time: str) -> dict:
    return {
        "event_id": event_id,
        "canonical_url": "/sport/.../event/" + event_id,
        "start_time": start_time,
        "name": game,
        "game": game,
        "status": status,
    }


PRE_GAME = _game(EVENT_ID, "PRE_GAME", "NYY@DET", "2026-06-22T22:10:00Z")
IN_PLAY_GAME = _game(LIVE_EVENT_ID, "IN_PLAY", "BOS@NYM", "2026-06-22T20:05:00Z")
FINAL_GAME = _game(FINAL_EVENT_ID, "FINAL", "CHC@LAD", "2026-06-22T17:05:00Z")


def test_mlb_default_markets():
    engine = ESPNEngine(league="mlb")
    assert "pitching_strikeouts" in engine.markets
    assert engine.markets == set(default_scrape_markets_for_league("mlb"))


async def _pinned_version() -> str:
    return ESPN_APP_VERSION


def _patch_chain(monkeypatch, *, games):
    payload = json.loads(PITCHER_DRAWER.read_text(encoding="utf-8"))

    async def fake_ensure(**_kwargs):
        return "install-1", "token-1"

    async def fake_section_id(api, league):
        return "Section:lines"

    async def fake_games(api, section_id):
        return games

    async def fake_sections(api, *, canonical_url, league):
        event_id = canonical_url.split("/")[-1]
        return [{"slug": "pitcher-props", "section_id": "Section:p:Event:" + event_id}]

    async def fake_drawers(api, *, section_id):
        event_id = section_id.split("Event:")[-1]
        return [
            {
                "drawer_id": f"Drawer:1:PitcherStrikeouts(O/U):Event:{event_id}",
                "group_id": "PitcherStrikeouts(O/U)",
                "label_text": "Pitcher Strikeouts (O/U)",
                "section_slug": "pitcher-props",
                "kind": "ou",
            }
        ]

    async def fake_content(api, *, drawer_id, group_id, section_slug):
        return payload

    monkeypatch.setattr(ENGINE + "resolve_app_version", _pinned_version)
    monkeypatch.setattr(ENGINE + "ensure_espn_token", fake_ensure)
    monkeypatch.setattr(ENGINE + "fetch_lines_section_id", fake_section_id)
    monkeypatch.setattr(ENGINE + "fetch_games", fake_games)
    monkeypatch.setattr(ENGINE + "fetch_event_prop_sections", fake_sections)
    monkeypatch.setattr(ENGINE + "fetch_section_drawers", fake_drawers)
    monkeypatch.setattr(ENGINE + "fetch_drawer_content", fake_content)
    monkeypatch.setattr(ENGINE + "_JITTER_SECONDS", 0.0)


@pytest.mark.asyncio
async def test_scrape_pitcher_strikeouts_from_fixture(monkeypatch):
    _patch_chain(monkeypatch, games=[PRE_GAME])

    engine = ESPNEngine(markets=["pitching_strikeouts"], league="mlb")
    props = await engine.scrape()

    assert {p["market"] for p in props} == {"pitching_strikeouts"}
    assert {p["player"] for p in props} == {"Framber Valdez", "Gerrit Cole"}
    assert props[0]["league"] == "MLB"
    assert props[0]["event_start"] == "2026-06-22T22:10:00Z"
    assert count_espn_line_rows(props) == 2


@pytest.mark.asyncio
async def test_scrape_unknown_market_sends_no_requests(monkeypatch):
    requests = _nba_transport(monkeypatch)

    assert await ESPNEngine(markets=["fantasy_pts"], league="nba").scrape() == []
    assert requests == []


@pytest.mark.asyncio
async def test_scrape_skips_final_games(monkeypatch):
    _patch_chain(monkeypatch, games=[PRE_GAME, IN_PLAY_GAME, FINAL_GAME])

    props = await ESPNEngine(markets=["pitching_strikeouts"], league="mlb").scrape()

    assert {p["event_id"] for p in props} == {EVENT_ID, LIVE_EVENT_ID}


@pytest.mark.asyncio
async def test_scrape_stamps_is_live_for_in_play(monkeypatch):
    _patch_chain(monkeypatch, games=[PRE_GAME, IN_PLAY_GAME])

    engine = ESPNEngine(markets=["pitching_strikeouts"], league="mlb")
    props = await engine.scrape()

    pre_game_props = [p for p in props if p.get("event_id") == EVENT_ID]
    live_props = [p for p in props if p.get("event_id") == LIVE_EVENT_ID]

    assert pre_game_props, "expected PRE_GAME props"
    assert all("is_live" not in p for p in pre_game_props)
    assert live_props, "expected IN_PLAY props"
    assert all(p.get("is_live") is True for p in live_props)


@pytest.mark.asyncio
async def test_scrape_live_only_keeps_only_in_play_events(monkeypatch):
    _patch_chain(monkeypatch, games=[PRE_GAME, IN_PLAY_GAME])

    engine = ESPNEngine(markets=["pitching_strikeouts"], league="mlb", live_only=True)
    props = await engine.scrape()

    assert {p["event_id"] for p in props} == {LIVE_EVENT_ID}


@pytest.mark.asyncio
async def test_explicit_game_urls_bypass_slate_status_filter(monkeypatch):
    _patch_chain(monkeypatch, games=[FINAL_GAME])

    engine = ESPNEngine(
        markets=["pitching_strikeouts"],
        league="mlb",
        game_urls=[PRE_GAME["canonical_url"], FINAL_GAME["canonical_url"]],
    )
    props = await engine.scrape()

    players_per_drawer = 2
    assert len(props) == players_per_drawer * len(engine.explicit_game_urls)


NBA_LINES = FIX / "espn_lines_games.json"
NBA_EVENT_PAGES = FIX / "espn_nba_event_pages.json"
NBA_EVENT_SECTIONS = FIX / "espn_nba_event_sections.json"
NBA_STL_BLK_DRAWER = FIX / "espn_nba_milestone_stl_blk_pregame.json"
STL_BLK_GROUP_ID = "bffa1d59-bb91-4b27-ba42-eb31a3abc89c"


def nba_handler(
    requests: list[httpx.Request], *, other_drawer_status: int = 404
) -> Callable[[httpx.Request], httpx.Response]:
    lines = json.loads(NBA_LINES.read_text(encoding="utf-8"))
    event_pages = json.loads(NBA_EVENT_PAGES.read_text(encoding="utf-8"))
    sections = json.loads(NBA_EVENT_SECTIONS.read_text(encoding="utf-8"))
    stl_blk = json.loads(NBA_STL_BLK_DRAWER.read_text(encoding="utf-8"))

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        operation = request.url.params["operationName"]
        variables = json.loads(request.url.params["variables"])
        if operation == "CompetitionPageSectionLinesTabNode":
            body = lines
        elif operation == "EventPage":
            body = event_pages[variables["canonicalUrl"].rsplit("/", 1)[-1]]
        elif operation == "EventSection":
            body = sections[variables["sectionId"]]
        elif operation == "EventDrawerContent":
            if variables["eventDrawerInput"]["groupId"] != STL_BLK_GROUP_ID:
                return httpx.Response(other_drawer_status, request=request)
            body = stl_blk
        else:
            return httpx.Response(404, request=request)
        return httpx.Response(200, json=body, request=request)

    return handler


def _nba_transport(monkeypatch, *, other_drawer_status: int = 404) -> list[httpx.Request]:
    requests: list[httpx.Request] = []
    handler = nba_handler(requests, other_drawer_status=other_drawer_status)

    async def fake_ensure(**_kwargs):
        return "install-1", "token-1"

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        ENGINE + "httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setattr(ENGINE + "resolve_app_version", _pinned_version)
    monkeypatch.setattr(ENGINE + "ensure_espn_token", fake_ensure)
    monkeypatch.setattr("scrapers.sportsbooks.espn_api.ensure_espn_token", fake_ensure)
    monkeypatch.setattr(ENGINE + "_JITTER_SECONDS", 0.0)
    return requests


@pytest.mark.asyncio
async def test_scrape_fetches_drawer_listed_in_two_sections_once(monkeypatch):
    requests = _nba_transport(monkeypatch)

    props = await ESPNEngine(markets=["stl+blk"], league="nba").scrape()

    drawer_fetches = [
        json.loads(r.url.params["variables"])["eventDrawerInput"]["groupId"]
        for r in requests
        if r.url.params["operationName"] == "EventDrawerContent"
    ]
    assert drawer_fetches == [STL_BLK_GROUP_ID]
    keys = [(p["player"], p["market"], p["line"]) for p in props]
    assert len(keys) == len(set(keys))
    assert {player for player, _, _ in keys} == {"Victor Wembanyama", "Devin Vassell"}
    assert len(keys) == 6 + 6


@pytest.mark.asyncio
async def test_scrape_sends_minted_install_id_and_token(monkeypatch):
    requests = _nba_transport(monkeypatch)

    await ESPNEngine(markets=["stl+blk"], league="nba").scrape()

    assert requests
    sent = {
        (r.headers.get("x-install-id"), r.headers.get("x-anonymous-authorization"))
        for r in requests
    }
    assert sent == {("install-1", "Bearer token-1")}
