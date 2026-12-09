import json
from pathlib import Path

import httpx
import pytest

from config.espn_competitions import (
    extract_event_prop_sections,
    extract_games,
    extract_section_drawers,
)
from scrapers.sportsbooks.espn_api import (
    ESPNGraphQLClient,
    count_espn_line_rows,
    flatten_drawer_content,
    flatten_milestone_drawer_content,
    persisted_query_params,
    persisted_query_url,
)

FIX = Path("tests/fixtures")
PITCHER_DRAWER = FIX / "espn_drawer_pitcher_strikeouts.json"
LINES_GAMES = FIX / "espn_lines_games.json"
DRAWER_MIXED_STATUS = FIX / "espn_drawer_live_mixed_status.json"
EVENT_PAGE = FIX / "espn_event_page.json"
MILESTONE_DRAWER_SINGLES = FIX / "espn_milestone_drawer_singles.json"
EVENT_ID = "0d4827b4-814e-4761-8f15-73d0c62f5e33"
LIVE_EVENT_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
NBA_LIVE_EVENT_ID = "01d9e4ca-e579-4a12-9c43-57d7f6c1f3ff"
NBA_PREGAME_EVENT_ID = "ca49a1c6-3738-49f2-b6cd-1429d6ccd705"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_flatten_pitcher_strikeouts_ou():
    props = flatten_drawer_content(_load(PITCHER_DRAWER), event_id=EVENT_ID, league="mlb")
    assert {p["player"] for p in props} == {"Framber Valdez", "Gerrit Cole"}
    assert all(p["market"] == "pitching_strikeouts" for p in props)
    valdez = next(p for p in props if p["player"] == "Framber Valdez")
    line = valdez["lines"][0]
    assert line["line"] == 4.5
    assert line["over_odds"] == -155
    assert line["under_odds"] == 110
    assert line["is_main_line"] is True
    assert count_espn_line_rows(props) == 2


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


def test_extract_event_prop_sections_mlb():
    sections = extract_event_prop_sections(_load(EVENT_PAGE), league="mlb")
    slugs = {s["slug"] for s in sections}
    assert slugs == {"pitcher-props", "batter-props"}


def test_persisted_query_url_and_params():
    url = persisted_query_url("Startup")
    assert "/graphql/persisted_queries/" in url
    params = persisted_query_params("Startup", {"connectToken": "abc"})
    assert params["operationName"] == "Startup"
    assert "connectToken" in params["variables"]
    assert "sha256Hash" in params["extensions"]


def test_flatten_mixed_status_drawer_keeps_only_fully_open():
    props = flatten_drawer_content(_load(DRAWER_MIXED_STATUS), event_id=LIVE_EVENT_ID, league="mlb")
    assert len(props) == 1
    assert props[0]["player"] == "Gerrit Cole"
    assert props[0]["market"] == "pitching_strikeouts"
    line = props[0]["lines"][0]
    assert line["over_odds"] == -120
    assert line["under_odds"] == -115


@pytest.mark.asyncio
async def test_graphql_client_remints_on_401(monkeypatch):
    calls = {"n": 0}
    payload = _load(PITCHER_DRAWER)

    async def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(401, json={"error": "unauth"}, request=request)
        return httpx.Response(200, json=payload, request=request)

    async def fake_ensure(*, client, force_refresh):
        return "install", "fresh-token"

    monkeypatch.setattr("scrapers.sportsbooks.espn_api.ensure_espn_token", fake_ensure)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        api = ESPNGraphQLClient(client, "install", "stale-token")
        result = await api.request("EventDrawerContent", {"id": "x", "sectionSlug": "pitcher-props"})

    assert calls["n"] == 2
    assert api.token == "fresh-token"
    assert result is not None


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
    assert all(r["sportsbook"] == "ESPN" for r in rows)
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


def test_flatten_milestone_drops_suspended_selection():
    # J. Chisholm row has only a SUSPENDED selection — must not appear.
    rows = flatten_milestone_drawer_content(
        _load(MILESTONE_DRAWER_SINGLES),
        event_id=EVENT_ID,
        league="mlb",
        label_text="Singles",
    )
    assert not any(r["player"] == "J. Chisholm" for r in rows)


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


NBA_EVENT_SECTIONS = FIX / "espn_nba_event_sections.json"
NBA_POINTS_OU_PREGAME = FIX / "espn_nba_drawer_points_ou_pregame.json"
NBA_POINTS_MILESTONE_PREGAME = FIX / "espn_nba_milestone_points_pregame.json"
NBA_POINTS_MILESTONE_LIVE = FIX / "espn_nba_milestone_points_live.json"


def _nba_section(event_id: str, slug: str) -> dict:
    for payload in _load(NBA_EVENT_SECTIONS).values():
        section = payload["data"]["eventSection"]
        if section["slug"] == slug and event_id in section["id"]:
            return payload
    raise KeyError((event_id, slug))


@pytest.mark.parametrize(
    ("slug", "expected"),
    [
        (
            "player-combos",
            {
                ("milestone", "Pts + Reb + Ast"),
                ("milestone", "Pts + Reb"),
                ("milestone", "Pts + Ast"),
                ("milestone", "Reb + Ast"),
                ("milestone", "Steals + Blocks"),
                ("ou", "Pts+Reb+Ast(O/U)"),
                ("ou", "Pts+Reb(O/U)"),
                ("ou", "Pts+Ast(O/U)"),
                ("ou", "Reb+Ast(O/U)"),
            },
        ),
        (
            "player-defense",
            {("milestone", "Blocks"), ("milestone", "Steals"), ("milestone", "Steals + Blocks")},
        ),
        ("player-points", {("milestone", "Points"), ("ou", "Points(O/U)")}),
    ],
)
def test_extract_section_drawers_routes_nba_props(slug, expected):
    drawers = extract_section_drawers(_nba_section(NBA_PREGAME_EVENT_ID, slug))
    routed = {
        (d["kind"], d["label_text"] if d["kind"] == "milestone" else d["group_id"])
        for d in drawers
    }
    assert routed == expected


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


def test_flatten_nba_live_points_milestone_keeps_open_priced_rungs():
    rows = flatten_milestone_drawer_content(
        _load(NBA_POINTS_MILESTONE_LIVE),
        event_id=NBA_LIVE_EVENT_ID,
        league="nba",
        label_text="Points",
    )
    ladder = {(r["player"], r["line"]): r["over_odds"] for r in rows}
    assert ladder == {
        ("Jayson Tatum", 24.5): -150,
        ("Jayson Tatum", 29.5): 185,
        ("Jayson Tatum", 34.5): 450,
        ("Jayson Tatum", 39.5): 1200,
        ("Jayson Tatum", 44.5): 3000,
        ("Nickeil Alexander-Walker", 14.5): -215,
        ("Nickeil Alexander-Walker", 19.5): 140,
        ("Nickeil Alexander-Walker", 24.5): 375,
        ("Nickeil Alexander-Walker", 29.5): 800,
        ("Nickeil Alexander-Walker", 34.5): 2000,
    }
    assert len(rows) == len(ladder)
    assert all(r["market"] == "points" and r["line_kind"] == "milestone" for r in rows)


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
