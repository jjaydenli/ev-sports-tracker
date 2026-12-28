import json
from pathlib import Path

import httpx

from config.tsb_competitions import (
    extract_event_prop_sections,
    extract_games,
    extract_section_drawers,
)
from config.tsb_queries import TSB_PERSISTED_QUERIES, TSB_PERSISTED_QUERY_VERSION
from scrapers.sportsbooks.tsb.tsb_api import (
    TSBGraphQLClient,
    flatten_drawer_content,
    flatten_milestone_drawer_content,
    persisted_query_params,
    persisted_query_url,
)
from scrapers.sportsbooks.tsb.tsb_auth import save_token_cache

FIX = Path("tests/fixtures")
LINES_GAMES = FIX / "tsb_lines_games.json"
DRAWER_PITCHER_STRIKEOUTS = FIX / "tsb_drawer_pitcher_strikeouts.json"
DRAWER_MIXED_STATUS = FIX / "tsb_drawer_live_mixed_status.json"
EVENT_PAGE = FIX / "tsb_event_page.json"
MILESTONE_DRAWER_SINGLES = FIX / "tsb_milestone_drawer_singles.json"
STARTUP = FIX / "tsb_startup_anonymous_token.json"
EVENT_ID = "0d4827b4-814e-4761-8f15-73d0c62f5e33"
LIVE_EVENT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
NBA_LIVE_EVENT_ID = "01d9e4ca-e579-4a12-9c43-57d7f6c1f3ff"
NBA_PREGAME_EVENT_ID = "ca49a1c6-3738-49f2-b6cd-1429d6ccd705"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_extract_games_from_lines_fixture():
    games = extract_games(_load(LINES_GAMES))
    by_id = {g["event_id"]: g for g in games}
    assert set(by_id) == {NBA_LIVE_EVENT_ID, NBA_PREGAME_EVENT_ID}
    live, pregame = by_id[NBA_LIVE_EVENT_ID], by_id[NBA_PREGAME_EVENT_ID]
    assert (live["status"], live["game"]) == ("IN_PLAY", "BOS@ATL")
    assert (pregame["status"], pregame["game"]) == ("PRE_GAME", "SAS@MEM")
    assert live["name"] == "Boston Celtics @ Atlanta Hawks"
    assert live["canonical_url"] == (
        "/sport/basketball/organization/united-states/competition/nba/event/"
        + NBA_LIVE_EVENT_ID
    )


def test_extract_games_lists_a_repeated_game_once():
    payload = _load(LINES_GAMES)
    captured_games = extract_games(payload)
    for shelf in payload["data"]["competitionSection"]["sectionChildren"]:
        if shelf["__typename"] == "MarketplaceShelf":
            shelf["marketplaceShelfChildren"] *= 2

    assert extract_games(payload) == captured_games


def test_extract_event_prop_sections_mlb():
    sections = extract_event_prop_sections(_load(EVENT_PAGE), league="mlb")
    slugs = {s["slug"] for s in sections}
    assert slugs == {"pitcher-props", "batter-props"}


def test_persisted_query_sends_its_registered_hash_in_the_path_and_the_extensions():
    registered_hash = TSB_PERSISTED_QUERIES["Startup"]
    url = persisted_query_url("Startup")
    assert url.endswith(f"/graphql/persisted_queries/{registered_hash}")

    params = persisted_query_params("Startup", {"connectToken": "abc"})
    assert params["operationName"] == "Startup"
    assert json.loads(params["variables"]) == {"connectToken": "abc"}
    assert json.loads(params["extensions"]) == {
        "persistedQuery": {"version": TSB_PERSISTED_QUERY_VERSION, "sha256Hash": registered_hash}
    }


def test_flatten_mixed_status_drawer_keeps_only_fully_open():
    props = flatten_drawer_content(_load(DRAWER_MIXED_STATUS), event_id=LIVE_EVENT_ID, league="mlb")
    assert len(props) == 1
    assert props[0]["player"] == "Gerrit Cole"
    assert props[0]["market"] == "pitching_strikeouts"
    line = props[0]["lines"][0]
    assert line["over_odds"] == -120
    assert line["under_odds"] == -115


def test_flatten_drawer_skips_a_market_that_is_not_an_over_under():
    payload = _load(DRAWER_PITCHER_STRIKEOUTS)
    cards = payload["data"]["eventDrawer"]["drawerChildren"][0]["marketplaceShelfChildren"]
    (cole_market,) = [
        market
        for card in cards
        for market in card["markets"]
        if market["name"] == "Gerrit Cole Total Strikeouts"
    ]
    cole_market["type"] = "LIST"

    props = flatten_drawer_content(payload, event_id=EVENT_ID, league="mlb")

    assert [prop["player"] for prop in props] == ["Framber Valdez"]


async def test_expired_saved_token_is_replaced_by_a_newly_minted_one(tmp_path, monkeypatch):
    startup = _load(STARTUP)
    drawer = _load(NBA_POINTS_OU_PREGAME)
    monkeypatch.delenv("TSB_INSTALL_ID", raising=False)
    monkeypatch.chdir(tmp_path)
    save_token_cache("install-1", "expired-token")
    minted = f"Bearer {startup['data']['startup']['anonymousToken']}"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["operationName"] == "Startup":
            return httpx.Response(200, json=startup)
        if request.headers["x-anonymous-authorization"] != minted:
            return httpx.Response(401)
        return httpx.Response(200, json=drawer)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        api = TSBGraphQLClient(client, "install-1", "expired-token")
        assert await api.request("EventDrawerContent", {}) == drawer


def test_flatten_milestone_singles_from_fixture():
    rows = flatten_milestone_drawer_content(
        _load(MILESTONE_DRAWER_SINGLES),
        event_id=EVENT_ID,
        league="mlb",
        label_text="Singles",
        section_slug="batter-props",
    )
    players = {r["player"] for r in rows}
    assert "Jazz Chisholm Jr." in players
    assert "A. Judge" in players
    assert all(r["market"] == "singles" for r in rows)
    assert all(r["line_kind"] == "milestone" for r in rows)
    assert all(r["sportsbook"] == "theScore Bet" for r in rows)
    assert all(r["under_odds"] is None for r in rows)

    chisholm_rows = [r for r in rows if r["player"] == "Jazz Chisholm Jr."]
    lines = {r["line"] for r in chisholm_rows}
    assert 0.5 in lines
    assert 1.5 in lines

    row_05 = next(r for r in chisholm_rows if r["line"] == 0.5)
    assert row_05["over_odds"] == -175
    assert row_05["is_main_line"] is True
    assert row_05["milestone_threshold"] == 1

    row_15 = next(r for r in chisholm_rows if r["line"] == 1.5)
    assert row_15["over_odds"] == 250
    assert row_15["is_main_line"] is False

    judge_rows = [r for r in rows if r["player"] == "A. Judge"]
    assert len(judge_rows) == 1
    assert judge_rows[0]["line"] == 0.5
    assert judge_rows[0]["over_odds"] == -155


def test_flatten_milestone_drops_suspended_market():
    # "Someone Else" is in a SUSPENDED market — must not appear.
    rows = flatten_milestone_drawer_content(
        _load(MILESTONE_DRAWER_SINGLES),
        event_id=EVENT_ID,
        league="mlb",
        label_text="Singles",
    )
    assert not any(r["player"] == "Someone Else" for r in rows)


def test_flatten_milestone_unknown_label_returns_empty():
    rows = flatten_milestone_drawer_content(
        _load(MILESTONE_DRAWER_SINGLES),
        event_id=EVENT_ID,
        league="mlb",
        label_text="UnknownStat",
    )
    assert rows == []


NBA_EVENT_SECTIONS = FIX / "tsb_nba_event_sections.json"
NBA_POINTS_OU_PREGAME = FIX / "tsb_nba_drawer_points_ou_pregame.json"
NBA_POINTS_MILESTONE_PREGAME = FIX / "tsb_nba_milestone_points_pregame.json"
NBA_POINTS_MILESTONE_LIVE = FIX / "tsb_nba_milestone_points_live.json"


_NBA_DRAWERS_NOT_SCRAPED = {
    "Double Double": "yes/no market, no line to compare",
    "Triple Double": "yes/no market, no line to compare",
    "1st Qtr Points": "quarter line, Betr's lines are full game",
    "1st Qtr Rebounds": "quarter line, Betr's lines are full game",
    "1st Qtr Assists": "quarter line, Betr's lines are full game",
}


def test_every_drawer_an_nba_game_lists_is_scraped_or_skipped_by_name():
    sections = _load(NBA_EVENT_SECTIONS).values()
    listed = {
        child["labelText"]
        for payload in sections
        for child in payload["data"]["eventSection"]["sectionChildren"]
        if child["__typename"] == "Drawer"
    }
    scraped = {d["label_text"] for payload in sections for d in extract_section_drawers(payload)}
    skipped = set(_NBA_DRAWERS_NOT_SCRAPED)

    assert not listed - scraped - skipped, f"drawers with no market: {listed - scraped - skipped}"
    assert not scraped & skipped, f"scraped as full-game lines: {scraped & skipped}"


def test_flatten_nba_points_ou_one_line_per_player():
    props = flatten_drawer_content(
        _load(NBA_POINTS_OU_PREGAME), event_id=NBA_PREGAME_EVENT_ID, league="nba"
    )
    by_player = {p["player"]: p for p in props}
    assert len(props) == len(by_player) == 14
    assert all(p["market"] == "points" and len(p["lines"]) == 1 for p in props)
    wemby = by_player["Victor Wembanyama"]["lines"][0]
    assert (wemby["line"], wemby["over_odds"], wemby["under_odds"]) == (30.5, -105, -125)
    castle = by_player["Stephon Castle"]["lines"][0]
    assert (castle["line"], castle["over_odds"], castle["under_odds"]) == (15.5, -130, 100)


def test_flatten_nba_milestone_skips_rows_card_twin_of_markets_card():
    rows = flatten_milestone_drawer_content(
        _load(NBA_POINTS_MILESTONE_PREGAME),
        event_id=NBA_PREGAME_EVENT_ID,
        league="nba",
        label_text="Points",
    )
    market_ids = [r["market_id"] for r in rows]
    assert len(market_ids) == len(set(market_ids))
    assert {r["player"] for r in rows} == {
        "Victor Wembanyama",
        "Keldon Johnson",
        "Isaiah Stewart",
    }
    assert len(rows) == 6 + 3 + 4


TATUM_30_PLUS_ID = "MarketSelection:73cb10c9-7e9a-4ada-87d1-2dbadc224f69"
TATUM_35_PLUS_ID = "MarketSelection:16b70eb3-b4ad-4e21-99a0-d7dbef24f4eb"


def _edit_selections(payload: dict, selection_id: str, **fields) -> None:
    for shelf in payload["data"]["eventDrawer"]["drawerChildren"]:
        for card in shelf["marketplaceShelfChildren"]:
            groups = [m["selections"] for m in card.get("markets") or []]
            groups += [r["selections"] for r in card.get("rows") or [] if r]
            for selection in (s for group in groups for s in group if s):
                if selection["id"] == selection_id:
                    selection.update(fields)


def test_flatten_nba_milestone_drops_suspended_and_unpriced_rungs():
    payload = _load(NBA_POINTS_MILESTONE_LIVE)
    _edit_selections(payload, TATUM_30_PLUS_ID, status="SUSPENDED")
    _edit_selections(payload, TATUM_35_PLUS_ID, odds=None)

    def ladder(drawer: dict) -> set:
        rows = flatten_milestone_drawer_content(
            drawer, event_id=NBA_LIVE_EVENT_ID, league="nba", label_text="Points"
        )
        return {(r["player"], r["line"]) for r in rows}

    captured = ladder(_load(NBA_POINTS_MILESTONE_LIVE))
    dropped = {("Jayson Tatum", 29.5), ("Jayson Tatum", 34.5)}
    assert dropped <= captured
    assert ladder(payload) == captured - dropped
