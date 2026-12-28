import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from config.tsb_competitions import extract_games
from config.tsb_queries import TSB_APP_VERSION
from scrapers.sportsbooks.tsb.tsb_api import (
    count_tsb_line_rows,
    flatten_drawer_content,
    flatten_milestone_drawer_content,
)
from scrapers.sportsbooks.tsb.tsb_auth import TSBAuthError
from scrapers.sportsbooks.tsb.tsb_engine import TSBEngine

FIX = Path("tests/fixtures")
PITCHER_DRAWER = FIX / "tsb_drawer_pitcher_strikeouts.json"
EVENT_ID = "0d4827b4-814e-4761-8f15-73d0c62f5e33"
LIVE_EVENT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
FINAL_EVENT_ID = "ffffffff-0000-1111-2222-333333333333"
ENGINE = "scrapers.sportsbooks.tsb.tsb_engine."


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


async def _pinned_version() -> str:
    return TSB_APP_VERSION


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
    monkeypatch.setattr(ENGINE + "ensure_tsb_token", fake_ensure)
    monkeypatch.setattr(ENGINE + "fetch_lines_section_id", fake_section_id)
    monkeypatch.setattr(ENGINE + "fetch_games", fake_games)
    monkeypatch.setattr(ENGINE + "fetch_event_prop_sections", fake_sections)
    monkeypatch.setattr(ENGINE + "fetch_section_drawers", fake_drawers)
    monkeypatch.setattr(ENGINE + "fetch_drawer_content", fake_content)
    monkeypatch.setattr(ENGINE + "_JITTER_SECONDS", 0.0)


@pytest.mark.asyncio
async def test_scrape_pitcher_strikeouts_from_fixture(monkeypatch):
    _patch_chain(monkeypatch, games=[PRE_GAME])

    engine = TSBEngine(markets=["pitching_strikeouts"], league="mlb")
    props = await engine.scrape()

    assert {p["market"] for p in props} == {"pitching_strikeouts"}
    assert {p["player"] for p in props} == {"Framber Valdez", "Gerrit Cole"}
    assert props[0]["league"] == "MLB"
    assert props[0]["event_start"] == "2026-06-22T22:10:00Z"
    assert count_tsb_line_rows(props) == 2


@pytest.mark.asyncio
async def test_scrape_unknown_market_sends_no_requests(monkeypatch):
    requests = _nba_transport(monkeypatch)

    assert await TSBEngine(markets=["fantasy_pts"], league="nba").scrape() == []
    assert requests == []


@pytest.mark.asyncio
async def test_scrape_skips_final_games(monkeypatch):
    _patch_chain(monkeypatch, games=[PRE_GAME, IN_PLAY_GAME, FINAL_GAME])

    props = await TSBEngine(markets=["pitching_strikeouts"], league="mlb").scrape()

    assert {p["event_id"] for p in props} == {EVENT_ID, LIVE_EVENT_ID}


NBA_LINES = FIX / "tsb_lines_games.json"
NBA_EVENT_PAGES = FIX / "tsb_nba_event_pages.json"
NBA_EVENT_SECTIONS = FIX / "tsb_nba_event_sections.json"
NBA_STL_BLK_DRAWER = FIX / "tsb_nba_milestone_stl_blk_pregame.json"
STL_BLK_GROUP_ID = "bffa1d59-bb91-4b27-ba42-eb31a3abc89c"


def nba_handler(requests: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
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
                return httpx.Response(404, request=request)
            body = stl_blk
        elif operation == "CompetitionDrawerContent":
            if variables["competitionDrawerInput"]["groupId"] != STL_BLK_GROUP_ID:
                return httpx.Response(404, request=request)
            body = {"data": {"competitionDrawer": stl_blk["data"]["eventDrawer"]}}
        else:
            return httpx.Response(404, request=request)
        return httpx.Response(200, json=body, request=request)

    return handler


def _nba_transport(monkeypatch) -> list[httpx.Request]:
    requests: list[httpx.Request] = []
    _use_transport(monkeypatch, nba_handler(requests))
    return requests


def _use_transport(monkeypatch, handler: Callable[[httpx.Request], Any]) -> None:
    async def fake_ensure(**_kwargs):
        return "install-1", "token-1"

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        ENGINE + "httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setattr(ENGINE + "resolve_app_version", _pinned_version)
    monkeypatch.setattr(ENGINE + "ensure_tsb_token", fake_ensure)
    monkeypatch.setattr("scrapers.sportsbooks.tsb.tsb_api.ensure_tsb_token", fake_ensure)
    monkeypatch.setattr(ENGINE + "_JITTER_SECONDS", 0.0)


@pytest.mark.asyncio
async def test_per_game_scrape_fetches_drawer_listed_in_two_sections_once(monkeypatch):
    requests = _nba_transport(monkeypatch)
    pages = json.loads(NBA_EVENT_PAGES.read_text(encoding="utf-8"))

    props = await TSBEngine(
        markets=["stl+blk"], league="nba", game_urls=[f"/event/{event_id}" for event_id in pages]
    ).scrape()

    drawer_fetches = [
        json.loads(r.url.params["variables"])["eventDrawerInput"]["groupId"]
        for r in requests
        if r.url.params["operationName"] == "EventDrawerContent"
    ]
    assert drawer_fetches == [STL_BLK_GROUP_ID]
    keys = [(p["player"], p["market"], p["line"]) for p in props]
    assert len(keys) == len(set(keys))
    assert {player for player, _, _ in keys} == {"Victor Wembanyama", "Devin Vassell"}
    stl_blk_lines_per_player_in_capture = 6
    assert len(keys) == stl_blk_lines_per_player_in_capture * 2


@pytest.mark.asyncio
async def test_per_game_drawer_rejecting_a_fresh_token_fails_the_scrape(monkeypatch):
    serve = nba_handler([])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["operationName"] == "EventDrawerContent":
            return httpx.Response(401, request=request)
        return serve(request)

    _use_transport(monkeypatch, handler)
    pages = json.loads(NBA_EVENT_PAGES.read_text(encoding="utf-8"))
    engine = TSBEngine(
        markets=["stl+blk"], league="nba", game_urls=[f"/event/{event_id}" for event_id in pages]
    )

    with pytest.raises(TSBAuthError, match="token"):
        await engine.scrape()


@pytest.mark.asyncio
async def test_scrape_sends_minted_install_id_and_token(monkeypatch):
    requests = _nba_transport(monkeypatch)

    await TSBEngine(markets=["stl+blk"], league="nba").scrape()

    assert requests
    sent = {
        (r.headers.get("x-install-id"), r.headers.get("x-anonymous-authorization"))
        for r in requests
    }
    assert sent == {("install-1", "Bearer token-1")}


NBA_LEAGUE_DRAWERS = FIX / "tsb_nba_league_drawers.json"
ASSISTS_OU_GROUP_ID = "Assists(O/U)"
ASSISTS_MILESTONE_GROUP_ID = "0cc6fc04-dae2-4020-b827-4f42eab33028"
BLOCKS_GROUP_ID = "e4e2f665-9ce0-44de-923a-c893c34b5cda"
_NO_MARKET = {
    "data": {"competitionDrawer": None},
    "errors": [{"message": "No market components found, cannot build drawer"}],
}


def _league_drawer_transport(
    monkeypatch, capture: dict, *, failing_group_id: str = ""
) -> list[tuple[str, str]]:
    sent: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        operation = request.url.params["operationName"]
        variables = json.loads(request.url.params["variables"])
        target = ""
        if operation == "CompetitionPageSectionLinesTabNode":
            body = capture["lines"]
        elif operation == "EventPage":
            target = variables["canonicalUrl"].rsplit("/", 1)[-1]
            body = capture["event_pages"][target]
        elif operation == "EventSection":
            target = variables["sectionId"].rsplit(":", 1)[-1]
            body = capture["event_sections"][variables["sectionId"]]
        elif operation == "EventDrawerContent":
            drawer = variables["eventDrawerInput"]
            target = drawer["eventId"].removeprefix("Event:")
            body = capture["event_drawers"][drawer["groupId"]][target]
        elif operation == "CompetitionDrawerContent":
            drawer = variables["competitionDrawerInput"]
            target = drawer["groupId"]
            league = (drawer["sportSlug"], drawer["organizationSlug"], drawer["competitionSlug"])
            assert league == ("basketball", "united-states", "nba")
            if target == failing_group_id:
                return httpx.Response(500, request=request)
            body = capture["league_drawers"].get(target, _NO_MARKET)
        else:
            return httpx.Response(404, request=request)
        sent.append((operation, target))
        return httpx.Response(200, json=body, request=request)

    _use_transport(monkeypatch, handler)
    return sent


def _mark_live(capture: dict, event_id: str) -> None:
    lines = json.dumps(capture["lines"])
    start = lines.index(f'"id": "StandardEvent:{event_id}"')
    capture["lines"] = json.loads(
        lines[:start] + lines[start:].replace('"status": "PRE_GAME"', '"status": "IN_PLAY"', 1)
    )


def _row_keys(props: list[dict]) -> set[tuple]:
    return {
        (
            prop["event_id"],
            prop["player"],
            prop["market"],
            prop["line_kind"],
            line["line"],
            line["over_odds"],
            line["under_odds"],
        )
        for prop in props
        for line in prop.get("lines") or [prop]
    }


def _per_game_row_keys(capture: dict) -> set[tuple]:
    props: list[dict] = []
    for event_id, payload in capture["event_drawers"][ASSISTS_OU_GROUP_ID].items():
        props += flatten_drawer_content(
            payload, event_id=event_id, league="nba", group_id=ASSISTS_OU_GROUP_ID
        )
    for event_id, payload in capture["event_drawers"][BLOCKS_GROUP_ID].items():
        props += flatten_milestone_drawer_content(
            payload, event_id=event_id, league="nba", label_text="Blocks"
        )
    return _row_keys(props)


@pytest.mark.asyncio
async def test_pregame_league_drawers_give_the_per_game_rows_in_one_request_per_drawer(
    monkeypatch,
):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    sent = _league_drawer_transport(monkeypatch, capture)

    props = await TSBEngine(markets=["assists", "blocks"], league="nba").scrape()

    expected = _per_game_row_keys(capture)
    assert {kind for _, _, _, kind, *_ in expected} == {"ou", "milestone"}
    assert _row_keys(props) == expected
    matchups = {g["event_id"]: g["game"] for g in extract_games(capture["lines"])}
    assert len(matchups) == 2
    assert {(p["event_id"], p["game"]) for p in props} == set(matchups.items())
    slate, assists_ou, assists_milestone, blocks = 1, 1, 1, 1
    assert len(sent) == slate + assists_ou + assists_milestone + blocks


@pytest.mark.asyncio
async def test_live_game_rows_come_from_the_league_drawer_marked_live(monkeypatch):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    live_id, pregame_id = capture["event_pages"]
    expected = _per_game_row_keys(capture)
    _mark_live(capture, live_id)
    sent = _league_drawer_transport(monkeypatch, capture)

    props = await TSBEngine(markets=["assists", "blocks"], league="nba").scrape()

    assert _row_keys(props) == expected
    assert {p["event_id"] for p in props if p.get("is_live")} == {live_id}
    assert pregame_id in {p["event_id"] for p in props}
    assert [op for op, _ in sent if op.startswith("Event")] == []


@pytest.mark.asyncio
async def test_live_only_league_drawer_keeps_only_the_live_game(monkeypatch):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    live_id, _ = capture["event_pages"]
    _mark_live(capture, live_id)
    _league_drawer_transport(monkeypatch, capture)

    props = await TSBEngine(markets=["assists", "blocks"], league="nba", live_only=True).scrape()

    assert {p["event_id"] for p in props} == {live_id}


@pytest.mark.asyncio
async def test_market_empty_league_wide_is_named_in_one_warning(monkeypatch, warnings):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    _league_drawer_transport(monkeypatch, capture)

    await TSBEngine(markets=["assists", "blocks"], league="nba").scrape()

    assert len(warnings) == 1, warnings
    assert "Assists milestones" in warnings[0]
    assert ASSISTS_OU_GROUP_ID not in warnings[0]
    assert "Blocks" not in warnings[0]


@pytest.mark.asyncio
async def test_failed_market_request_is_not_a_missing_market(monkeypatch, warnings):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    _league_drawer_transport(monkeypatch, capture, failing_group_id=ASSISTS_MILESTONE_GROUP_ID)

    props = await TSBEngine(markets=["assists", "blocks"], league="nba").scrape()

    assert len({p["event_id"] for p in props}) == 2
    assert warnings == []


@pytest.mark.asyncio
async def test_live_game_and_single_pregame_game_never_warn_of_a_missing_market(
    monkeypatch, warnings
):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    live_id, pregame_id = capture["event_pages"]
    _mark_live(capture, live_id)
    _league_drawer_transport(monkeypatch, capture)

    props = await TSBEngine(markets=["assists", "blocks"], league="nba").scrape()

    assert {p["event_id"] for p in props} == {live_id, pregame_id}
    assert warnings == []


def _refusing_transport(
    monkeypatch, capture: dict, refusal: Callable[[str, str], int | None]
) -> tuple[list[str], list[str]]:
    reads: list[str] = []
    mints: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0)
        if request.url.params["operationName"] == "CompetitionPageSectionLinesTabNode":
            return httpx.Response(200, json=capture["lines"], request=request)
        variables = json.loads(request.url.params["variables"])
        group_id = variables["competitionDrawerInput"]["groupId"]
        reads.append(group_id)
        status = refusal(request.headers["x-anonymous-authorization"], group_id)
        if status:
            return httpx.Response(status, request=request)
        body = capture["league_drawers"].get(group_id, _NO_MARKET)
        return httpx.Response(200, json=body, request=request)

    async def mint(**_kwargs):
        mints.append(f"token-{len(mints) + 2}")
        return "install-1", mints[-1]

    _use_transport(monkeypatch, handler)
    monkeypatch.setattr("scrapers.sportsbooks.tsb.tsb_api.ensure_tsb_token", mint)
    return reads, mints


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "mint_count", "retries"),
    [(403, 1, 1), (429, 0, 0)],
    ids=["refused_after_refresh", "rate_limited"],
)
async def test_blocked_scrape_stops_sending_and_keeps_rows_already_served(
    monkeypatch, status, mint_count, retries
):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    reads, mints = _refusing_transport(
        monkeypatch,
        capture,
        lambda token, group_id: None if group_id == ASSISTS_OU_GROUP_ID else status,
    )
    engine = TSBEngine(league="nba")

    props = await engine.scrape()

    assert {p["market"] for p in props} == {"assists"}
    assert len(mints) == mint_count
    served = 1
    assert len(reads) <= served + engine.concurrency + retries


@pytest.mark.asyncio
async def test_expired_token_is_refreshed_once_and_every_market_is_read(monkeypatch):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    reads, mints = _refusing_transport(
        monkeypatch, capture, lambda token, group_id: 401 if token == "Bearer token-1" else None
    )

    props = await TSBEngine(markets=["assists", "blocks"], league="nba").scrape()

    assert _row_keys(props) == _per_game_row_keys(capture)
    assert len(mints) == 1
    assert set(reads) == {ASSISTS_OU_GROUP_ID, ASSISTS_MILESTONE_GROUP_ID, BLOCKS_GROUP_ID}


@pytest.mark.asyncio
async def test_failed_token_refresh_stops_the_requests_still_waiting(monkeypatch):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    reads, _ = _refusing_transport(monkeypatch, capture, lambda token, group_id: 401)

    async def failing_mint(**_kwargs):
        raise TSBAuthError("Startup refused")

    monkeypatch.setattr("scrapers.sportsbooks.tsb.tsb_api.ensure_tsb_token", failing_mint)

    with pytest.raises(TSBAuthError):
        await TSBEngine(league="nba", concurrency=1).scrape()

    assert len(reads) == 1
