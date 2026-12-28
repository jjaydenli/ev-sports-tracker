from __future__ import annotations

from parsers.tsb_parser import parse_tsb_prop, parse_tsb_props


def _base_tsb() -> dict:
    return {
        "sportsbook": "theScore Bet",
        "player": "Shohei Ohtani",
        "market": "pitching_strikeouts",
        "line": 6.5,
        "over_odds": -115,
        "under_odds": -115,
        "is_main_line": True,
        "league": "MLB",
        "event_start": "2026-07-01T21:00:00.000Z",
    }


def test_parse_tsb_prop_league_uppercased() -> None:
    raw = {**_base_tsb(), "league": "mlb"}
    prop = parse_tsb_prop(raw)
    assert prop is not None
    assert prop["league"] == "MLB"


def test_parse_tsb_prop_missing_player_returns_none() -> None:
    raw = {**_base_tsb()}
    del raw["player"]
    assert parse_tsb_prop(raw) is None


def test_parse_tsb_prop_missing_line_returns_none() -> None:
    raw = {**_base_tsb()}
    del raw["line"]
    assert parse_tsb_prop(raw) is None


def test_every_line_of_a_ladder_keeps_its_games_details() -> None:
    details = {
        "sportsbook": "theScore Bet",
        "player": "Shohei Ohtani",
        "market": "pitching_strikeouts",
        "event_id": "0d4827b4-814e-4761-8f15-73d0c62f5e33",
        "league": "MLB",
        "event_start": "2026-07-01T21:00:00.000Z",
        "game": "LAD@SF",
        "is_live": True,
    }
    ladder = [
        {"line": 5.5, "over_odds": -130, "under_odds": 110, "is_main_line": True},
        {"line": 6.5, "over_odds": -115, "under_odds": -115, "is_main_line": False},
    ]

    props = parse_tsb_props([{**details, "lines": ladder}])

    assert [{key: prop.get(key) for key in ladder[0]} for prop in props] == ladder
    assert [{key: prop.get(key) for key in details} for prop in props] == [details, details]


def test_parse_tsb_props_skips_rows_with_missing_odds() -> None:
    raw = [
        {"player": "P", "market": "hits", "line": 1.5, "over_odds": -120, "under_odds": -120},
        {"player": "Q", "market": "hits"},  # no line entry
        {"player": "R", "market": "hits", "line": 1.5, "over_odds": None, "under_odds": -120},
    ]
    props = parse_tsb_props(raw)
    assert len(props) == 1
    assert props[0]["player"] == "P"


def test_parse_tsb_prop_no_is_live_key_when_absent() -> None:
    prop = parse_tsb_prop(_base_tsb())
    assert prop is not None
    assert "is_live" not in prop


def test_parse_tsb_prop_accepts_milestone_row_with_null_under_odds() -> None:
    raw = {
        "sportsbook": "theScore Bet",
        "player": "Jazz Chisholm Jr.",
        "market": "singles",
        "line": 0.5,
        "line_kind": "milestone",
        "over_odds": -175,
        "under_odds": None,
        "is_main_line": True,
        "milestone_threshold": 1,
    }
    prop = parse_tsb_prop(raw)
    assert prop is not None
    assert prop["player"] == "Jazz Chisholm Jr."
    assert prop["line_kind"] == "milestone"
    assert prop["over_odds"] == -175
    assert prop["under_odds"] is None


def test_parse_tsb_prop_still_rejects_ou_row_with_null_under_odds() -> None:
    raw = {**_base_tsb(), "under_odds": None}
    assert parse_tsb_prop(raw) is None
