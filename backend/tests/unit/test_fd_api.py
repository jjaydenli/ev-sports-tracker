import json
from pathlib import Path

import pytest

from config.fd_markets import (
    FD_LIVE_SGP_TAB,
    FD_LIVE_TAB_MARKETS_BY_LEAGUE,
    FD_PREGAME_TAB_MARKETS_BY_LEAGUE,
    parse_player_milestone_market_type,
    parse_player_ou_market_type,
)
from scrapers.sportsbooks.fd.fd_api import (
    flatten_event_page_response,
    flatten_player_milestone_market,
    flatten_player_ou_market,
    merge_prop_rows,
)

EVENT_PAGE_FIXTURE_PATH = Path("tests/fixtures/fd_event_35639109_player_points.json")
EVENT_ID = "35639109"
WEMBANYAMA = "Victor Wembanyama"


@pytest.fixture
def event_page_payload() -> dict:
    return json.loads(EVENT_PAGE_FIXTURE_PATH.read_text(encoding="utf-8"))


def test_parse_player_ou_market_type():
    assert parse_player_ou_market_type("PLAYER_A_TOTAL_POINTS") == ("points", False)
    assert parse_player_ou_market_type("PLAYER_H_ALT_TOTAL_REBOUNDS") == (
        "rebounds",
        True,
    )
    assert parse_player_ou_market_type("PLAYER_A_TOTAL_MADE_3_POINT_FIELD_GOALS") == (
        "threes",
        False,
    )
    assert parse_player_ou_market_type("PLAYER_B_ALT_TOTAL_PTS_+_REB_+_AST") == (
        "pra",
        True,
    )
    assert parse_player_ou_market_type("PITCHER_C_TOTAL_STRIKEOUTS", league="mlb") == (
        "pitching_strikeouts",
        False,
    )
    assert parse_player_ou_market_type("TO_SCORE_25+_POINTS") is None
    assert parse_player_ou_market_type("MONEY_LINE") is None


def test_flatten_alt_ladder_uses_one_point_increments(event_page_payload):
    markets = event_page_payload["attachments"]["markets"]
    alt = next(
        m for m in markets.values() if m["marketType"] == "PLAYER_A_ALT_TOTAL_POINTS"
    )

    props = flatten_player_ou_market(
        alt,
        event_id=EVENT_ID,
        tab="player-points",
        canonical_market="points",
    )

    wemby = sorted(
        [p for p in props if p["player"] == WEMBANYAMA],
        key=lambda row: row["line"],
    )
    assert len(wemby) == 18
    assert wemby[0]["line"] == 17.5
    assert wemby[-1]["line"] == 34.5
    assert all(row["is_main_line"] is False for row in wemby)
    diffs = {wemby[i + 1]["line"] - wemby[i]["line"] for i in range(len(wemby) - 1)}
    assert diffs == {1.0}


def test_merge_prop_rows_prefers_main_line(event_page_payload):
    markets = event_page_payload["attachments"]["markets"]
    main = next(
        m for m in markets.values() if m["marketType"] == "PLAYER_A_TOTAL_POINTS"
    )
    alt = next(
        m for m in markets.values() if m["marketType"] == "PLAYER_A_ALT_TOTAL_POINTS"
    )
    main_rows, alt_rows = (
        flatten_player_ou_market(
            fd_market, event_id=EVENT_ID, tab="player-points", canonical_market="points"
        )
        for fd_market in (main, alt)
    )

    for line_rows in (main_rows + alt_rows, alt_rows + main_rows):
        wemby_255 = next(
            row
            for row in merge_prop_rows(line_rows)
            if row["player"] == WEMBANYAMA and row["line"] == 25.5
        )
        assert wemby_255["is_main_line"] is True


MILESTONE_FIXTURE_PATH = Path("tests/fixtures/fd_event_35733870_milestones.json")
MILESTONE_EVENT_ID = "35733870"
VLAAD = "Vladimir Guerrero Jr."


def test_flatten_mlb_milestone_fixture():
    payload = json.loads(MILESTONE_FIXTURE_PATH.read_text(encoding="utf-8"))

    batter_props = flatten_event_page_response(
        payload,
        event_id=MILESTONE_EVENT_ID,
        tab="batter-props",
        markets={"total_bases", "hits"},
        league="mlb",
    )
    pitcher_props = flatten_event_page_response(
        payload,
        event_id=MILESTONE_EVENT_ID,
        tab="pitcher-props",
        markets={"pitching_strikeouts"},
        league="mlb",
    )

    milestone_props = [p for p in batter_props if p["line_kind"] == "milestone"]
    ou_props = [p for p in pitcher_props if p["line_kind"] == "ou"]

    assert ou_props
    assert milestone_props

    vlad_tb = next(
        p for p in milestone_props if p["player"] == VLAAD and p["market"] == "total_bases"
    )
    lines = sorted(vlad_tb["lines"], key=lambda row: row["line"])
    assert [row["milestone_threshold"] for row in lines] == [2, 3, 4]
    assert [row["line"] for row in lines] == [1.5, 2.5, 3.5]
    assert all(row["under_odds"] is None for row in lines)
    assert all(row["over_odds"] is not None for row in lines)

    vlad_hits = next(
        p for p in milestone_props if p["player"] == VLAAD and p["market"] == "hits"
    )
    hit_line = vlad_hits["lines"][0]
    assert hit_line["milestone_threshold"] == 1
    assert hit_line["line"] == 0.5


LIVE_EVENT_ID = "36257605"
LIVE_SGP_FIXTURE_PATH = Path("tests/fixtures/fd_event_36257605_live_sgp.json")
LIVE_COMBOS_FIXTURE_PATH = Path("tests/fixtures/fd_event_36257605_player_combos.json")
LIVE_UNPRICED_FIXTURE_PATH = Path(
    "tests/fixtures/fd_event_36257605_live_sgp_unpriced.json"
)


def _market_by_type(path: Path, market_type: str) -> dict:
    markets = json.loads(path.read_text(encoding="utf-8"))["attachments"]["markets"]
    return next(m for m in markets.values() if m["marketType"] == market_type)


@pytest.mark.parametrize(
    "path, market_type, player, market, line, threshold, over_odds",
    [
        # Prices are the capture's winRunnerOdds for each runner (2026-11-01, LAC@GS).
        (LIVE_SGP_FIXTURE_PATH, "2+_MADE_THREES", "Darius Garland",
         "threes", 1.5, 2, -168),
        (LIVE_COMBOS_FIXTURE_PATH, "TO_RECORD_35+_PTS_+_AST", "Yaxel Lendeborg",
         "pts+ast", 34.5, 35, -145),
    ],
)
def test_flatten_nba_milestone_runner_row(
    path, market_type, player, market, line, threshold, over_odds
):
    rows = flatten_player_milestone_market(
        _market_by_type(path, market_type),
        event_id=LIVE_EVENT_ID,
        tab="live-sgp",
        league="nba",
    )
    row = next(r for r in rows if r["player"] == player)
    assert row["market"] == market
    assert row["line"] == line
    assert row["milestone_threshold"] == threshold
    assert row["over_odds"] == over_odds
    assert row["under_odds"] is None
    assert row["line_kind"] == "milestone"


def test_flatten_nba_milestone_drops_unpriced_runners():
    """Both runners on this OPEN market are ACTIVE with no winRunnerOdds."""
    fd_market = _market_by_type(LIVE_UNPRICED_FIXTURE_PATH, "8+_MADE_THREES")
    assert parse_player_milestone_market_type(
        fd_market["marketType"], league="nba"
    ) == ("threes", 8)
    rows = flatten_player_milestone_market(
        fd_market, event_id=LIVE_EVENT_ID, tab="live-sgp", league="nba"
    )
    assert rows == []


PREGAME_COMBOS_FIXTURE_PATH = Path(
    "tests/fixtures/fd_event_36457684_player_combos.json"
)


def test_shortened_market_name_still_yields_the_full_player_name():
    props = flatten_event_page_response(
        json.loads(PREGAME_COMBOS_FIXTURE_PATH.read_text(encoding="utf-8")),
        event_id="36457684",
        tab="player-combos",
    )

    assert [
        (line["line"], line["over_odds"], line["under_odds"])
        for line in _line(props, "Shai Gilgeous-Alexander", "pra", "ou")
    ] == [(41.5, -112, -118)]


def _flatten_pregame_page(fixture: str, event_id: str, tab: str) -> list[dict]:
    payload = json.loads(Path(f"tests/fixtures/{fixture}").read_text(encoding="utf-8"))
    return flatten_event_page_response(
        payload,
        event_id=event_id,
        tab=tab,
        markets=set(FD_PREGAME_TAB_MARKETS_BY_LEAGUE["nba"][tab]),
        league="nba",
    )


def test_pregame_parlay_page_yields_only_its_own_full_game_markets():
    props = _flatten_pregame_page(
        "fd_event_36457683_same_game_parlay.json", "36457683", "same-game-parlay-"
    )

    assert [
        (line["line"], line["over_odds"], line["under_odds"])
        for line in _line(props, "RJ Barrett", "points", "ou")
    ] == [(22.5, -114, -114)]
    assert [
        (line["line"], line["over_odds"])
        for line in _line(props, "RJ Barrett", "points", "milestone")
    ] == [(14.5, -950), (19.5, -225)]
    assert {line["market_type"] for prop in props for line in prop["lines"]} == {
        "PLAYER_H_TOTAL_POINTS",
        "TO_SCORE_15+_POINTS",
        "TO_SCORE_20+_POINTS",
    }


def test_ou_line_with_one_unpriced_side_yields_no_row():
    barrett_points = _market_by_type(
        Path("tests/fixtures/fd_event_36457683_same_game_parlay.json"), "PLAYER_H_TOTAL_POINTS"
    )
    flatten = {"event_id": "36457683", "tab": "same-game-parlay-", "canonical_market": "points"}
    assert len(flatten_player_ou_market(barrett_points, **flatten)) == 1

    under = next(r for r in barrett_points["runners"] if r["runnerName"].endswith("Under"))
    del under["winRunnerOdds"]

    assert flatten_player_ou_market(barrett_points, **flatten) == []


def test_pregame_defense_page_yields_blocks():
    props = _flatten_pregame_page(
        "fd_event_36457683_player_defense.json", "36457683", "player-defense"
    )

    assert [
        (line["line"], line["over_odds"], line["under_odds"])
        for line in _line(props, "Anthony Davis", "blocks", "ou")
    ] == [(1.5, -114, -114)]
    assert [
        (line["line"], line["over_odds"])
        for line in _line(props, "Anthony Davis", "blocks", "milestone")
    ] == [(1.5, -114)]


def _flatten_live_sgp(**overrides) -> list[dict]:
    kwargs = {
        "event_id": LIVE_EVENT_ID,
        "tab": FD_LIVE_SGP_TAB,
        "markets": set(FD_LIVE_TAB_MARKETS_BY_LEAGUE["nba"][FD_LIVE_SGP_TAB]),
        "league": "nba",
        "is_live": True,
        **overrides,
    }
    payload = json.loads(LIVE_SGP_FIXTURE_PATH.read_text(encoding="utf-8"))
    return flatten_event_page_response(payload, **kwargs)


def _line(props: list[dict], player: str, market: str, line_kind: str) -> list[dict]:
    return [
        line
        for p in props
        if p["player"] == player and p["market"] == market and p["line_kind"] == line_kind
        for line in p["lines"]
    ]


@pytest.mark.parametrize(
    "path, event_id, is_live",
    [
        (LIVE_SGP_FIXTURE_PATH, LIVE_EVENT_ID, False),  # page inPlay true
        (EVENT_PAGE_FIXTURE_PATH, EVENT_ID, True),  # page inPlay false
    ],
)
def test_flatten_skips_page_whose_in_play_differs(path, event_id, is_live):
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert flatten_event_page_response(
        payload,
        event_id=event_id,
        tab="same-game-parlay-",
        markets=None,
        league="nba",
        is_live=is_live,
    ) == []


def test_flatten_live_page_skips_suspended_markets():
    """Brandin Podziemski's points O/U is SUSPENDED with both runners ACTIVE and priced."""
    props = _flatten_live_sgp()
    assert _line(props, "Kris Dunn", "assists", "ou"), "OPEN markets still flatten"
    assert _line(props, "Brandin Podziemski", "points", "ou") == []


def test_flatten_pregame_page_skips_a_market_edited_to_closed():
    payload = json.loads(
        Path("tests/fixtures/fd_event_36457683_same_game_parlay.json").read_text(encoding="utf-8")
    )
    barrett_points = next(
        market
        for market in payload["attachments"]["markets"].values()
        if market["marketType"] == "PLAYER_H_TOTAL_POINTS"
    )
    barrett_points["marketStatus"] = "CLOSED"

    props = flatten_event_page_response(
        payload, event_id="36457683", tab="same-game-parlay-", markets={"points"}, league="nba"
    )

    assert _line(props, "RJ Barrett", "points", "milestone"), "OPEN markets still flatten"
    assert _line(props, "RJ Barrett", "points", "ou") == []
