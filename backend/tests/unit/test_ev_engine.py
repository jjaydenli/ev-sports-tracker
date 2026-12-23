import pytest

from core.engine import (
    _favored_no_vig,
    build_prop_key,
    find_ev_opportunities,
)
from utils.math_utils import BETR_STANDARD_BREAKEVEN_ODDS, american_to_implied


def _betr_prop(
    player: str,
    market: str,
    line: float,
    *,
    over_odds: int | None = -120,
    under_odds: int | None = -120,
    event_start: str = "2026-06-19T23:00:00.000Z",
) -> dict:
    return {
        "sportsbook": "Betr",
        "player": player,
        "market": market,
        "line": line,
        "prop_type": "standard",
        "over_odds": over_odds,
        "under_odds": under_odds,
        "event_start": event_start,
    }


def _dk_prop(
    player: str,
    market: str,
    line: float,
    over: int,
    under: int,
    *,
    event_start: str = "2026-06-19T23:00:00.000Z",
) -> dict:
    return {
        "sportsbook": "DraftKings",
        "player": player,
        "market": market,
        "line": line,
        "over_odds": over,
        "under_odds": under,
        "event_start": event_start,
    }


def test_favored_no_vig_picks_higher_probability_side():
    side, prob = _favored_no_vig(0.48, 0.52)
    assert side == "under"
    assert prob == 0.52


_LUKA_BETR = {
    "sportsbook": "Betr",
    "player": "Luka Dončić",
    "market": "points",
    "line": 33.5,
    "prop_type": "standard",
    "over_odds": -120,
    "under_odds": -120,
    "league": "NBA",
    "event_start": "2026-12-22T03:00Z",
}
_LUKA_DK = {
    "sportsbook": "DraftKings",
    "player": "Luka Doncic",
    "market": "points",
    "line": 33.5,
    "line_kind": "ou",
    "over_odds": -109,
    "under_odds": -117,
    "league": "NBA",
    "event_start": "2026-12-22T03:10:00.0000000Z",
}
_PORTIS_BETR = {
    **_LUKA_BETR,
    "player": "Bobby Portis Jr.",
    "line": 6.5,
    "event_start": "2026-12-22T00:30Z",
}
_PORTIS_FD = {
    "sportsbook": "FanDuel",
    "player": "Bobby Portis",
    "market": "points",
    "line": 6.5,
    "line_kind": "ou",
    "over_odds": -122,
    "under_odds": -104,
    "league": "NBA",
    "event_start": "2026-12-22T00:40:00.000Z",
}


def _renamed(betr_name: str, dk_name: str) -> tuple[dict, dict]:
    return {**_LUKA_BETR, "player": betr_name}, {**_LUKA_DK, "player": dk_name}


@pytest.mark.parametrize(
    ("betr", "book", "prefix"),
    [
        pytest.param(_LUKA_BETR, _LUKA_DK, "dk", id="accent"),
        pytest.param(_PORTIS_BETR, _PORTIS_FD, "fd", id="suffix"),
        pytest.param(*_renamed("A.J. Green", "AJ Green"), "dk", id="edited-dots"),
        pytest.param(
            *_renamed("De'Andre Hunter", "DeAndre Hunter"), "dk", id="edited-straight-apostrophe"
        ),
        pytest.param(
            *_renamed("De’Andre Hunter", "DeAndre Hunter"), "dk", id="edited-curly-apostrophe"
        ),
        pytest.param(
            *_renamed("Collin Murray-Boyles", "Collin Murray Boyles"), "dk", id="edited-hyphen"
        ),
        *(
            pytest.param(
                *_renamed(f"Bobby Portis {suffix}", "Bobby Portis"), "dk", id=f"edited-{suffix}"
            )
            for suffix in ("Sr.", "II", "III", "IV")
        ),
    ],
)
def test_player_spelled_differently_by_book_is_priced(betr, book, prefix):
    books = {"dk": [], "fd": []} | {prefix: [book]}

    rows = find_ev_opportunities([betr], books["dk"], fanduel_props=books["fd"])

    assert [
        (row["player"], row[f"{prefix}_over_odds"], row[f"{prefix}_under_odds"]) for row in rows
    ] == [(betr["player"], book["over_odds"], book["under_odds"])]


def test_build_prop_key_includes_league_when_present():
    base = _betr_prop("Aaron Judge", "hits", 1.5)
    base["league"] = "MLB"
    assert build_prop_key(base) == "aaron judge|hits|1.5|MLB"


def test_find_ev_opportunities_includes_league_from_dfs_prop():
    betr = _betr_prop("Aaron Judge", "hits", 1.5)
    betr["league"] = "MLB"
    dk = [_dk_prop("Aaron Judge", "hits", 1.5, -115, -110)]
    dk[0]["league"] = "MLB"

    results = find_ev_opportunities([betr], dk)

    assert results
    assert all(row["league"] == "MLB" for row in results)


@pytest.mark.parametrize(
    ("dk_over", "dk_under", "expected_side", "expected_ev"),
    [
        # Hand oracle: implied 0.58333 / 0.45455, de-vig over = 0.58333 / 1.03788 = 0.56204;
        # EV = 0.56204 - 120/220 = +0.0166.
        (-140, 120, "over", 0.0166),
        # Mirror image: under carries the 0.56204 fair probability.
        (120, -140, "under", 0.0166),
    ],
)
def test_find_ev_opportunities_default_path_emits_only_better_side(
    dk_over, dk_under, expected_side, expected_ev
):
    """min_ev unset (the CLI default) must not leak the losing leg of a 2-way market."""
    betr = [_betr_prop("Test Player", "points", 20.5)]
    dk = [_dk_prop("Test Player", "points", 20.5, dk_over, dk_under)]

    results = find_ev_opportunities(betr, dk)

    assert [(row["side"], row["ev"]) for row in results] == [(expected_side, expected_ev)]


def test_find_ev_opportunities_exact_coin_flip_collapses_to_single_ou_row():
    """Symmetric sharp line de-vigs to exactly 50/50, so neither side is better."""
    betr = [_betr_prop("Test Player", "points", 20.5)]
    dk = [_dk_prop("Test Player", "points", 20.5, -115, -115)]

    results = find_ev_opportunities(betr, dk)

    # Hand oracle: fair 0.5 each side; EV = 0.5 - 120/220 = -0.0455.
    assert len(results) == 1
    assert results[0]["side"] == "O/U"
    assert results[0]["side_hit_pct"] == 50.0
    assert results[0]["ev"] == -0.0455
    assert results[0]["plus_ev"] is False


def test_find_ev_opportunities_filters_at_negative_min_ev_threshold():
    betr = [_betr_prop("Test Player", "points", 20.5)]
    dk = [_dk_prop("Test Player", "points", 20.5, -110, -110)]

    unfiltered = find_ev_opportunities(betr, dk)
    assert len(unfiltered) == 1
    assert unfiltered[0]["ev"] == pytest.approx(-0.0455, abs=1e-4)

    filtered = find_ev_opportunities(betr, dk, min_ev=-0.05)
    assert len(filtered) == 1

    filtered_tighter = find_ev_opportunities(betr, dk, min_ev=-0.04)
    assert filtered_tighter == []


def test_top_n_keeps_the_best_rows_best_first():
    betr = [
        _betr_prop("Losing Player", "assists", 3.5),
        _betr_prop("Second Player", "points", 10.5),
        _betr_prop("Best Player", "rebounds", 5.5),
    ]
    dk = [
        _dk_prop("Losing Player", "assists", 3.5, -110, -110),
        _dk_prop("Second Player", "points", 10.5, -140, 120),
        _dk_prop("Best Player", "rebounds", 5.5, 130, -150),
    ]

    results = find_ev_opportunities(betr, dk, top_n=2)

    assert [row["player"] for row in results] == ["Best Player", "Second Player"]


def test_breakeven_probability_matches_betr_standard_odds():
    assert BETR_STANDARD_BREAKEVEN_ODDS == -120
    assert american_to_implied(BETR_STANDARD_BREAKEVEN_ODDS) == pytest.approx(
        0.5454545, rel=1e-4
    )


def test_row_is_live_only_when_the_betr_prop_is():
    betr = _betr_prop("Test Player", "hits", 1.5)
    dk = _dk_prop("Test Player", "hits", 1.5, -110, -110)

    [pregame] = find_ev_opportunities([betr], [dk])
    [live] = find_ev_opportunities([{**betr, "is_live": True}], [{**dk, "is_live": True}])

    assert (pregame["is_live"], live["is_live"]) == (False, True)


def test_live_betr_ignores_pregame_sharp_same_matchup():
    """Live DFS rows must not pick up tomorrow's pregame sharp lines for the same teams."""
    betr_live = {
        **_betr_prop("Nathaniel Lowe", "hits", 0.5),
        "league": "MLB",
        "game": "CIN@NYY",
        "is_live": True,
    }
    dk_pregame = {
        **_dk_prop("Nathaniel Lowe", "hits", 0.5, -176, 132),
        "league": "MLB",
        "game": "CIN@NYY",
    }
    fd_pregame_milestone = {
        "sportsbook": "FanDuel",
        "player": "Nathaniel Lowe",
        "market": "hits",
        "line": 0.5,
        "line_kind": "milestone",
        "over_odds": -160,
        "game": "CIN@NYY",
        "league": "MLB",
    }

    results = find_ev_opportunities(
        [betr_live],
        [dk_pregame],
        fanduel_props=[fd_pregame_milestone],
    )

    assert results == []


def test_find_ev_opportunities_missing_event_start_pregame_fail_closed():
    """Pregame Betr without event_start must not match sharp lines (fail closed)."""
    betr = _betr_prop("Test Player", "points", 20.5)
    del betr["event_start"]
    dk = _dk_prop("Test Player", "points", 20.5, -140, 120)
    dk["event_start"] = "2026-06-20T23:00:00.000Z"

    assert find_ev_opportunities([betr], [dk]) == []


def test_find_ev_opportunities_freeman_series_uses_matching_day_only():
    """Betr today resolves against same-day DK only, not tomorrow's duplicate game."""
    betr = _betr_prop("Freddie Freeman", "total_bases", 1.5)
    betr["game"] = "BAL@LAD"
    betr["event_start"] = "2026-06-20T02:10:00.000Z"
    dk_today = _dk_prop("Freddie Freeman", "total_bases", 1.5, -106, -125)
    dk_today["game"] = "BAL@LAD"
    dk_today["event_start"] = "2026-06-20T02:10:00.000Z"
    dk_tomorrow = _dk_prop("Freddie Freeman", "total_bases", 1.5, 134, -179)
    dk_tomorrow["game"] = "BAL@LAD"
    dk_tomorrow["event_start"] = "2026-06-21T02:10:00.000Z"

    results = find_ev_opportunities([betr], [dk_today, dk_tomorrow])
    assert results
    assert results[0]["dk_over_odds"] == -106


def test_find_ev_opportunities_multi_book_filters_mismatched_event_hour():
    """Betr today uses DK only when FD row is tomorrow at the same line."""
    betr = _betr_prop("Test Player", "points", 20.5)
    betr["event_start"] = "2026-06-19T23:05:00.000Z"
    dk = _dk_prop("Test Player", "points", 20.5, -140, 120)
    dk["event_start"] = "2026-06-19T23:10:00.000Z"
    fd = {
        "sportsbook": "FanDuel",
        "player": "Test Player",
        "market": "points",
        "line": 20.5,
        "over_odds": -130,
        "under_odds": 110,
        "event_start": "2026-06-20T23:10:00.000Z",
    }

    results = find_ev_opportunities([betr], [dk], fanduel_props=[fd])
    assert results
    assert results[0]["dk_over_odds"] == -140
    assert results[0]["fd_over_odds"] is None
