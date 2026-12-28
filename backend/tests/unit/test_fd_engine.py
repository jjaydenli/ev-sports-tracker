import json
from pathlib import Path

import httpx
import pytest

from scrapers.sportsbooks.fd.fd_api import (
    count_fd_line_rows,
    flatten_event_page_response,
)
from scrapers.sportsbooks.fd.fd_engine import (
    FanDuelEngine,
    parse_event_ids,
)

EVENT_PAGE_FIXTURES = {
    "points": Path("tests/fixtures/fd_event_35639109_player_points.json"),
    "rebounds": Path("tests/fixtures/fd_event_35639109_player_rebounds.json"),
    "assists": Path("tests/fixtures/fd_event_35639109_player_assists.json"),
}
MLB_PITCHER_FIXTURE = Path("tests/fixtures/fd_event_35730475_pitcher_props.json")
MLB_EVENT_ID = "35730475"
PREGAME_SINGLE_STAT_TAB = "same-game-parlay-"


def _points_page_with_rebounds_and_assists() -> dict:
    pages = [
        json.loads(path.read_text(encoding="utf-8")) for path in EVENT_PAGE_FIXTURES.values()
    ]
    page = pages[0]
    for other in pages[1:]:
        page["attachments"]["markets"].update(other["attachments"]["markets"])
    return page


def test_parse_event_ids_merges_ids_and_urls_without_repeats():
    url = (
        "https://sportsbook.fanduel.com/basketball/nba/"
        "san-antonio-spurs-@-oklahoma-city-thunder-35639109"
    )
    assert parse_event_ids(event_ids=["35652199"] * 2, game_urls=[url] * 2) == [
        "35652199",
        "35639109",
    ]


@pytest.fixture
def mlb_pitcher_payload() -> dict:
    return json.loads(MLB_PITCHER_FIXTURE.read_text(encoding="utf-8"))


def _serve(monkeypatch, handler) -> None:
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "scrapers.sportsbooks.fd.fd_engine.httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )


@pytest.mark.asyncio
async def test_scrape_mlb_strikeouts_from_fixture(mlb_pitcher_payload, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["tab"] != "pitcher-props":
            return httpx.Response(404, request=request)
        return httpx.Response(200, json=mlb_pitcher_payload, request=request)

    _serve(monkeypatch, handler)

    props = await FanDuelEngine(
        event_ids=[MLB_EVENT_ID], markets=["pitching_strikeouts"], league="mlb"
    ).scrape()

    assert {(prop["player"], prop["market"], prop["league"]) for prop in props} == {
        ("Parker Messick", "pitching_strikeouts", "MLB"),
        ("Shane Drohan", "pitching_strikeouts", "MLB"),
    }
    assert count_fd_line_rows(props) == 2


PREGAME_SLATE_FIXTURE = Path("tests/fixtures/fd_league_nba_events.json")
LIVE_SLATE_FIXTURE = Path("tests/fixtures/fd_league_nba_live.json")
LIVE_EVENT_ID = "36257605"
LIVE_EVENT_IDS = {LIVE_EVENT_ID, "36257607"}
PREGAME_TABS = {PREGAME_SINGLE_STAT_TAB, "player-combos", "player-defense"}
LIVE_PAGE_FIXTURES = {
    "live-sgp": Path("tests/fixtures/fd_event_36257605_live_sgp.json"),
    "player-combos": Path("tests/fixtures/fd_event_36257605_player_combos.json"),
}
# The 2026-11-01 slate's NBA matchups other than the two in progress.
PREGAME_EVENT_IDS = {
    "36262171", "36262172", "36262173", "36262174", "36262175", "36262176",
    "36262177", "36262178", "36262180", "36262181", "36262182", "36262184",
}


def _route_fd_traffic(monkeypatch) -> list[tuple[str, str]]:
    """Serve the live slate, LAC@GS's live tabs, and a captured pregame points page.

    Live pages answer only for LAC@GS (TOR@LAL has no capture, so it 404s), and the
    pregame page answers only on its own tab, so each row's tab and event show which
    fetch produced it.
    """
    slate = json.loads(LIVE_SLATE_FIXTURE.read_text(encoding="utf-8"))
    live_pages = {
        tab: json.loads(path.read_text(encoding="utf-8"))
        for tab, path in LIVE_PAGE_FIXTURES.items()
    }
    requested: list[tuple[str, str]] = []
    pregame_page = _points_page_with_rebounds_and_assists()

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if params.get("page") == "CUSTOM":
            return httpx.Response(200, json=slate, request=request)
        tab, event_id = params["tab"], params["eventId"]
        requested.append((event_id, tab))
        if event_id == LIVE_EVENT_ID and tab in live_pages:
            return httpx.Response(200, json=live_pages[tab], request=request)
        if event_id in PREGAME_EVENT_IDS and tab == PREGAME_SINGLE_STAT_TAB:
            return httpx.Response(200, json=pregame_page, request=request)
        return httpx.Response(404, request=request)

    _serve(monkeypatch, handler)
    return requested


@pytest.mark.asyncio
async def test_scrape_routes_live_and_pregame_events_to_their_tabs(monkeypatch):
    """Oracle: the slate's per-market inPlay flags and the capture's rows per tab.

    Kris Dunn's assists 4.5 is on LAC@GS's live-sgp page, and pts+reb+ast is only on
    its player-combos page, so both live tabs must have been fetched for that event.
    """
    requested = _route_fd_traffic(monkeypatch)

    props = await FanDuelEngine(league="nba").scrape()

    assert sorted(requested) == sorted(
        [(event_id, tab) for event_id in PREGAME_EVENT_IDS for tab in PREGAME_TABS]
        + [(event_id, tab) for event_id in LIVE_EVENT_IDS for tab in LIVE_PAGE_FIXTURES]
    )

    live = [row for row in props if row.get("is_live")]
    pregame = [row for row in props if not row.get("is_live")]
    assert {row["event_id"] for row in live} == {LIVE_EVENT_ID}
    slate_open_date = "2026-11-02T01:42:00.000Z"
    assert {row.get("event_start") for row in live} == {slate_open_date}
    assert {row["tab"] for row in live} == set(LIVE_PAGE_FIXTURES)
    assert ("Kris Dunn", "assists") in {(row["player"], row["market"]) for row in live}
    assert "pra" in {row["market"] for row in live}
    assert {row["event_id"] for row in pregame} == PREGAME_EVENT_IDS
    assert {row["tab"] for row in pregame} == {PREGAME_SINGLE_STAT_TAB}


@pytest.mark.asyncio
async def test_scrape_live_only_fetches_only_live_events(monkeypatch):
    _route_fd_traffic(monkeypatch)

    props = await FanDuelEngine(league="nba", live_only=True).scrape()

    assert props
    assert {row["event_id"] for row in props} == {LIVE_EVENT_ID}
    assert all(row.get("is_live") for row in props)


@pytest.mark.asyncio
async def test_live_only_slate_without_a_live_game_is_not_a_problem(monkeypatch, warnings, errors):
    slate = json.loads(PREGAME_SLATE_FIXTURE.read_text(encoding="utf-8"))
    pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        pages.append(request.url.params["page"])
        return httpx.Response(200, json=slate, request=request)

    _serve(monkeypatch, handler)

    assert await FanDuelEngine(league="nba", live_only=True).scrape() == []
    assert pages == ["CUSTOM"]
    assert warnings + errors == []


@pytest.mark.asyncio
async def test_scrape_live_only_with_explicit_event_ids_returns_nothing(monkeypatch):
    """Explicit ids skip the slate, so their state is unknown and they stay pregame-only.

    A pregame id is the case that matters: its points page is served, so fetching it
    under live_only would return rows.
    """
    _route_fd_traffic(monkeypatch)

    engine = FanDuelEngine(event_ids=["36262178"], league="nba", live_only=True)

    assert await engine.scrape() == []


@pytest.mark.asyncio
async def test_scrape_returns_nothing_when_any_market_is_unknown(monkeypatch):
    _route_fd_traffic(monkeypatch)
    engine = FanDuelEngine(event_ids=["36262178"], markets=["points", "fantasy_pts"])
    assert await engine.scrape() == []


@pytest.mark.asyncio
async def test_scrape_keeps_only_the_requested_market(monkeypatch):
    served = flatten_event_page_response(
        _points_page_with_rebounds_and_assists(), event_id="36262178", tab=PREGAME_SINGLE_STAT_TAB
    )
    assert {prop["market"] for prop in served} == {"points", "rebounds", "assists"}
    _route_fd_traffic(monkeypatch)

    props = await FanDuelEngine(event_ids=["36262178"], markets=["rebounds"]).scrape()

    assert [(prop["player"], prop["market"], prop["line_kind"]) for prop in props] == [
        ("Victor Wembanyama", "rebounds", "ou")
    ]
    lines_in_capture = 8
    assert count_fd_line_rows(props) == lines_in_capture


@pytest.mark.asyncio
async def test_one_unreadable_page_is_logged_and_the_other_pages_rows_survive(monkeypatch, errors):
    good, bad = "36262178", "36262177"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["eventId"] == good:
            return httpx.Response(200, json=_points_page_with_rebounds_and_assists())
        return httpx.Response(200, text="<html>")

    _serve(monkeypatch, handler)

    props = await FanDuelEngine(event_ids=[bad, good], markets=["rebounds"]).scrape()

    assert {prop["event_id"] for prop in props} == {good}
    lines_in_capture = 8
    assert count_fd_line_rows(props) == lines_in_capture
    (line,) = errors
    assert bad in line
