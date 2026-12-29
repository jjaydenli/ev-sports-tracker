import math

import pytest

from config.settings import MILESTONE_CUT_DEFAULT_PREGAME, MILESTONE_CUT_SLOPE_PREGAME
from core.engine import (
    _devig_milestone_props,
    find_ev_opportunities,
    normalize_player_name,
)
from core.ladder_index import build_milestone_ladder, build_player_market_ladder
from core.line_adjustment import resolve_book_sharp_quote
from parsers.normalize import normalize_platform

_REMOVED_ADMISSION_GATE_MIN_FAIR_OVER = 0.6154


def test_resolve_exact_line_on_alternate():
    ladder = build_player_market_ladder(
        [
            {
                "player": "Test Player",
                "market": "points",
                "line": 29.5,
                "over_odds": -111,
                "under_odds": -115,
                "is_main_line": True,
            },
            {
                "player": "Test Player",
                "market": "points",
                "line": 28.5,
                "over_odds": -105,
                "under_odds": -125,
                "is_main_line": False,
            },
        ],
        normalize_player_name=normalize_player_name,
    )
    betr = {
        "player": "Test Player",
        "market": "points",
        "line": 28.5,
        "over_odds": -120,
        "under_odds": -120,
    }

    quote, reason = resolve_book_sharp_quote(
        "DraftKings", betr, ladder, None, normalize_player_name=normalize_player_name
    )

    assert reason is None
    assert quote is not None
    assert quote.adjustment_method == "dk_alt"
    assert quote.book_quote("DraftKings").over_odds == -105
    over_implied, under_implied = 105 / 205, 125 / 225
    assert quote.fair_over == pytest.approx(over_implied / (over_implied + under_implied))
    assert quote.ev_line_kind == "ou"


def test_resolve_no_bracket_returns_none():
    """A single-sided anchor (no bracketing pair) can't interpolate — refuse rather than guess."""
    ladder = build_player_market_ladder(
        [
            {
                "player": "Shai Gilgeous-Alexander",
                "market": "points",
                "line": 29.5,
                "over_odds": -145,
                "under_odds": 110,
                "is_main_line": True,
            },
        ],
        normalize_player_name=normalize_player_name,
    )
    betr = {
        "player": "Shai Gilgeous-Alexander",
        "market": "points",
        "line": 28.5,
        "over_odds": -120,
        "under_odds": -120,
    }

    quote, reason = resolve_book_sharp_quote(
        "DraftKings", betr, ladder, None, normalize_player_name=normalize_player_name
    )

    assert quote is None
    assert reason == "no_dk_bracket_for_interp"



def test_milestone_fallback_when_no_ou_bracket():
    """A single-sided OU anchor resolves to None, so milestone fallback still fires."""
    ou_ladder = build_player_market_ladder(
        [
            {
                "player": "Alex Caruso",
                "market": "steals",
                "line": 0.5,
                "over_odds": -200,
                "under_odds": 150,
                "is_main_line": True,
            },
        ],
        normalize_player_name=normalize_player_name,
    )
    milestone_ladder = build_milestone_ladder(
        _devig_milestone_props([
            {
                "player": "Alex Caruso",
                "market": "steals",
                "line": 1.5,
                "line_kind": "milestone",
                "milestone_threshold": 2,
                "over_odds": 110,
                "is_main_line": True,
            },
        ])[0],
        normalize_player_name=normalize_player_name,
    )
    betr = {
        "player": "Alex Caruso",
        "market": "steals",
        "line": 1.5,
        "over_odds": -120,
        "under_odds": -120,
    }

    quote, _ = resolve_book_sharp_quote(
        "DraftKings",
        betr,
        ou_ladder,
        milestone_ladder,
        normalize_player_name=normalize_player_name,
    )

    assert quote is not None
    assert quote.adjustment_method == "milestone_exact"
    assert quote.ev_line_kind == "milestone"


def test_find_ev_opportunities_skips_unbracketed_line_mismatch():
    betr = [
        {
            "sportsbook": "Betr",
            "player": "Shai Gilgeous-Alexander",
            "market": "points",
            "line": 28.5,
            "over_odds": -120,
            "under_odds": -120,
        }
    ]
    dk = [
        {
            "sportsbook": "DraftKings",
            "player": "Shai Gilgeous-Alexander",
            "market": "points",
            "line": 29.5,
            "over_odds": -145,
            "under_odds": 110,
            "is_main_line": True,
        }
    ]

    results = find_ev_opportunities(betr, dk)

    assert results == []


def test_fox_points_no_bracket_resolves_to_none():
    """De'Aaron Fox 13.5 under: DK scrape had 14.5 only (May 2026 audit) — no bracket, no quote."""
    betr = {
        "player": "De'Aaron Fox",
        "market": "points",
        "line": 13.5,
        "over_odds": -120,
        "under_odds": -120,
    }
    ladder = build_player_market_ladder(
        [
            {
                "player": "De'Aaron Fox",
                "market": "points",
                "line": 14.5,
                "over_odds": -102,
                "under_odds": -124,
                "is_main_line": True,
            },
        ],
        normalize_player_name=normalize_player_name,
    )

    quote, reason = resolve_book_sharp_quote(
        "DraftKings", betr, ladder, None, normalize_player_name=normalize_player_name
    )

    assert quote is None
    assert reason == "no_dk_bracket_for_interp"

    dk_rows = [
        {
            "sportsbook": "DraftKings",
            "player": "De'Aaron Fox",
            "market": "points",
            "line": 14.5,
            "over_odds": -102,
            "under_odds": -124,
            "is_main_line": True,
        },
    ]
    assert find_ev_opportunities(
        [{"sportsbook": "Betr", **betr}], dk_rows    ) == []


def test_find_ev_opportunities_prices_a_near_even_milestone_rung():
    betr = [
        {
            "sportsbook": "Betr",
            "player": "Alex Caruso",
            "market": "steals",
            "line": 1.5,
            "over_odds": -120,
            "under_odds": -120,
            "event_start": "2026-06-19T23:00:00.000Z",
        }
    ]
    dk = [
        {
            "sportsbook": "DraftKings",
            "player": "Alex Caruso",
            "market": "steals",
            "line": 1.5,
            "line_kind": "milestone",
            "milestone_threshold": 2,
            "over_odds": -140,
            "event_start": "2026-06-19T23:00:00.000Z",
        }
    ]
    raw = 140 / 240
    logit_fair = (
        math.log(raw / (1 - raw)) - MILESTONE_CUT_DEFAULT_PREGAME
    ) / MILESTONE_CUT_SLOPE_PREGAME
    fair_over = 1 / (1 + math.exp(-logit_fair))

    results = find_ev_opportunities(betr, dk)

    assert 0.5 < fair_over < _REMOVED_ADMISSION_GATE_MIN_FAIR_OVER
    assert [(row["side"], row["line_source"]) for row in results] == [
        ("over", "milestone_exact")
    ]
    assert results[0]["side_hit_pct"] == pytest.approx(100 * fair_over, abs=0.005)


def _ou_row(player, line, over, under, *, event_start="2026-06-19T23:05:00.000Z"):
    return {
        "player": player,
        "market": "hits",
        "line": line,
        "over_odds": over,
        "under_odds": under,
        "event_start": event_start,
    }


@pytest.mark.parametrize(
    ("second_over", "second_under"),
    [(140, 110), (-130, -105)],
    ids=["only-over-differs", "only-under-differs"],
)
def test_conflicting_collision_drops_pm_key_from_ladder(second_over, second_under):
    # Two distinct players collapse to one normalized name|market|hour key; their
    # same-line quotes conflict, so the whole key is dropped rather than silently
    # resolving to whichever row wrote last.
    ladder = build_player_market_ladder(
        [
            _ou_row("Will Smith", 0.5, -130, +110),
            _ou_row("Will Smith", 0.5, second_over, second_under),
        ],
        normalize_player_name=normalize_player_name,
    )
    assert "will smith|hits|2026-06-19T23" not in ladder

    betr = _ou_row("Will Smith", 0.5, -120, -120)
    quote, reason = resolve_book_sharp_quote(
        "DraftKings", betr, ladder, None, normalize_player_name=normalize_player_name
    )
    assert quote is None
    assert reason == "no_dk_market"


def _normalized_rows(platform: str, player: dict, prices: list[dict]) -> list[dict]:
    player = {"market": "hits", "event_start": "2026-06-19T23:05:00.000Z", **player}
    if platform == "draftkings":
        return normalize_platform(platform, [{**player, **price} for price in prices])
    return normalize_platform(platform, [{**player, "lines": prices}])


def _will_smith_rows(platform: str, line_kind: str, event_id: str, lines: list[float]) -> list[dict]:
    player = {"player": "Will Smith", "line_kind": line_kind, "event_id": event_id}
    under_odds = 110 if line_kind == "ou" else None
    prices = [{"line": line, "over_odds": -130, "under_odds": under_odds} for line in lines]
    return _normalized_rows(platform, player, prices)


def test_same_named_players_in_two_games_of_one_hour_get_no_price():
    betr = _ou_row("Will Smith", 1.5, -120, -120)
    first_game = _will_smith_rows("fanduel", "ou", "1", [0.5, 1.5])
    second_game = _will_smith_rows("fanduel", "ou", "2", [2.5])

    def priced(rows: list[dict]) -> list[dict]:
        return find_ev_opportunities([betr], [], fanduel_props=rows)

    assert len(priced(first_game)) == 1
    assert priced(first_game + second_game) == []


def test_over_under_and_milestone_of_two_same_named_players_get_no_price():
    betr = _ou_row("Will Smith", 1.5, -120, -120)
    over_under = _will_smith_rows("draftkings", "ou", "1", [0.5])

    def priced(milestone_event_id: str) -> list[dict]:
        milestone = _will_smith_rows("draftkings", "milestone", milestone_event_id, [1.5])
        return find_ev_opportunities([betr], over_under + milestone)

    assert len(priced("1")) == 1
    assert priced("2") == []


def test_same_named_players_in_one_book_leave_another_books_price():
    both_games = _will_smith_rows("draftkings", "milestone", "1", [1.5]) + _will_smith_rows(
        "draftkings", "milestone", "2", [2.5]
    )
    [row] = find_ev_opportunities(
        [_ou_row("Will Smith", 1.5, -120, -120)],
        both_games,
        fanduel_props=_will_smith_rows("fanduel", "milestone", "1", [1.5]),
    )
    assert row["sharp_books"] == ["FanDuel"]


def _betr_hits_row(team: str, league: str = "MLB") -> dict:
    return {**_ou_row("Max Muncy", 0.5, -120, -120), "league": league, "team": team}


def _book_hits_rows(
    platform: str, game: str, over: int, under: int, league: str = "MLB"
) -> list[dict]:
    player = {"player": "Max Muncy", "league": league, "game": game, "event_id": game}
    price = {"line": 0.5, "over_odds": over, "under_odds": under}
    return _normalized_rows(platform, player, [price])


@pytest.mark.parametrize(
    ("platform", "props_argument"), [("fanduel", "fanduel_props"), ("tsb", "tsb_props")]
)
def test_book_listing_only_the_other_same_named_player_gives_no_price(platform, props_argument):
    def priced(game: str) -> list[dict]:
        rows = _book_hits_rows(platform, game, -130, 100)
        return find_ev_opportunities([_betr_hits_row("LAD")], [], **{props_argument: rows})

    assert len(priced("LAD@SD")) == 1
    assert priced("ATH@SEA") == []


def test_book_listing_the_right_same_named_player_still_prices():
    [row] = find_ev_opportunities(
        [_betr_hits_row("LAD")],
        _book_hits_rows("draftkings", "ATH@SEA", -130, 100),
        fanduel_props=_book_hits_rows("fanduel", "LAD@SD", -150, 120),
    )
    assert row["sharp_books"] == ["FanDuel"]


def test_book_listing_both_same_named_players_prices_from_the_right_one():
    [row] = find_ev_opportunities(
        [_betr_hits_row("LAD")],
        _book_hits_rows("draftkings", "ATH@SEA", -130, 100)
        + _book_hits_rows("draftkings", "LAD@SD", -150, 120),
    )
    over_implied, under_implied = 150 / 250, 100 / 220
    assert row["hit_pct_by_book"]["DraftKings"] == pytest.approx(
        100 * over_implied / (over_implied + under_implied), abs=0.01
    )


def test_each_books_spelling_of_a_team_is_matched_to_betrs():
    def priced(league: str, betr_team: str, book_game: str) -> bool:
        rows = _book_hits_rows("draftkings", book_game, -150, 120, league)
        return bool(find_ev_opportunities([_betr_hits_row(betr_team, league)], rows))

    for league, book_game, betr_team in (
        ("MLB", "COL@A'S", "ATH"),
        ("MLB", "LAD@CWS", "CHW"),
        ("MLB", "CHC@SFG", "SF"),
        ("MLB", "SEA@WAS", "WSH"),
        ("NBA", "LAC@GSW", "GS"),
        ("NBA", "NOP@CHI", "NO"),
        ("NBA", "NYK@CLE", "NY"),
        ("NBA", "PHX@DEN", "PHO"),
        ("NBA", "SAS@OKC", "SA"),
        ("NBA", "WSH@BOS", "WAS"),
        ("WNBA", "PHO@SEA", "PHX"),
        ("WNBA", "WAS@IND", "WSH"),
    ):
        assert priced(league, betr_team, book_game), (league, book_game)
        assert not priced(league, "ATL", book_game), (league, book_game)
        assert not priced(league, betr_team, "ATL@MIN"), (league, betr_team)


@pytest.mark.parametrize(
    ("betr_team", "book_game", "unknown_code"),
    [("LAD", "QQA@SD", "QQA"), ("QQB", "LAD@SD", "QQB")],
    ids=["book-code", "betr-code"],
)
def test_unknown_team_code_keeps_the_price_and_warns_once(
    betr_team, book_game, unknown_code, warnings
):
    betr = _betr_hits_row(betr_team)
    rows = _book_hits_rows("draftkings", book_game, -150, 120)
    assert len(find_ev_opportunities([betr, betr], rows)) == 2
    [warning] = warnings
    assert unknown_code in warning


def test_identical_odds_duplicate_keeps_matching():
    # A harmless duplicate (same odds) overwrites silently and still resolves.
    ladder = build_player_market_ladder(
        [
            _ou_row("Solo Player", 0.5, -120, -110),
            _ou_row("Solo Player", 0.5, -120, -110),
        ],
        normalize_player_name=normalize_player_name,
    )
    betr = _ou_row("Solo Player", 0.5, -130, -130)
    quote, reason = resolve_book_sharp_quote(
        "DraftKings", betr, ladder, None, normalize_player_name=normalize_player_name
    )
    assert reason is None
    assert quote is not None
    assert quote.adjustment_method == "exact"
