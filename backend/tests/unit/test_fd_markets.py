import pytest

from config.fd_markets import (
    _STAT_SUFFIX_TO_CANONICAL_BY_LEAGUE,
    FD_LIVE_TAB_MARKETS_BY_LEAGUE,
    FD_PREGAME_TAB_MARKETS_BY_LEAGUE,
    default_scrape_markets_for_league,
    milestone_threshold_to_line,
    parse_player_milestone_market_type,
    parse_player_ou_market_type,
)
from scrapers.sportsbooks.fd_engine import scrape_targets_for_markets


def test_nba_parse_player_ou_market_type():
    assert parse_player_ou_market_type("PLAYER_A_TOTAL_POINTS", league="nba") == (
        "points",
        False,
    )
    assert parse_player_ou_market_type("PLAYER_H_ALT_TOTAL_REBOUNDS", league="nba") == (
        "rebounds",
        True,
    )


def test_mlb_parse_pitcher_strikeouts_market_type():
    assert parse_player_ou_market_type(
        "PITCHER_C_TOTAL_STRIKEOUTS", league="mlb"
    ) == ("pitching_strikeouts", False)
    assert parse_player_ou_market_type(
        "PITCHER_E_TOTAL_STRIKEOUTS", league="mlb"
    ) == ("pitching_strikeouts", False)
    assert parse_player_ou_market_type("PITCHER_C_STRIKEOUTS", league="mlb") is None
    assert parse_player_ou_market_type("TO_RECORD_2+_HITS", league="mlb") is None


def test_mlb_parse_player_milestone_market_type():
    assert parse_player_milestone_market_type(
        "TO_RECORD_2+_TOTAL_BASES", league="mlb"
    ) == ("total_bases", 2)
    assert parse_player_milestone_market_type(
        "TO_RECORD_3+_TOTAL_BASES", league="mlb"
    ) == ("total_bases", 3)
    assert parse_player_milestone_market_type(
        "PLAYER_TO_RECORD_A_HIT", league="mlb"
    ) == ("hits", 1)
    assert parse_player_milestone_market_type(
        "PLAYER_TO_RECORD_2+_HITS", league="mlb"
    ) == ("hits", 2)
    assert parse_player_milestone_market_type(
        "TO_RECORD_A_RUN", league="mlb"
    ) == ("runs", 1)
    assert parse_player_milestone_market_type(
        "TO_RECORD_AN_RBI", league="mlb"
    ) == ("rbi", 1)
    assert parse_player_milestone_market_type(
        "PLAYER_TO_RECORD_1+_HITS+RUNS+RBIS", league="mlb"
    ) == ("h+r+rbi", 1)
    assert parse_player_milestone_market_type(
        "TO_RECORD_A_STOLEN_BASE", league="mlb"
    ) is None
    assert parse_player_milestone_market_type(
        "PITCHER_C_TOTAL_STRIKEOUTS", league="mlb"
    ) is None


@pytest.mark.parametrize(
    "market_type, market_name, expected",
    [
        # marketType -> marketName pairs from the 2026-11-01 live NBA captures
        # (event 36257605); the expected value is read off FanDuel's display name.
        # Points, threes and pts+ast parse inside test_flatten_nba_milestone_runner_row.
        ("TO_RECORD_8+_REBOUNDS", "8+ Rebounds", ("rebounds", 8)),
        ("TO_RECORD_10+_ASSISTS", "10+ Assists", ("assists", 10)),
        ("TO_RECORD_25+_PTS_+_REB", "25+ Pts + Reb", ("pts+reb", 25)),
        ("TO_RECORD_10+_REB_+_AST", "10+ Reb + Ast", ("reb+ast", 10)),
        ("TO_RECORD_30+_PTS_+_REB_+_AST", "30+ Pts + Reb + Ast", ("pra", 30)),
    ],
)
def test_nba_parse_player_milestone_market_type(market_type, market_name, expected):
    assert (
        parse_player_milestone_market_type(market_type, league="nba") == expected
    ), market_name


@pytest.mark.parametrize(
    "market_type",
    [
        "TO_RECORD_A_DOUBLE_DOUBLE",  # singular TO_RECORD_A_ shape, unmapped stat
        "TO_RECORD_2+_STEALS",  # N+ shape matches, stat not in the NBA suffix table
        "PLAYER_C_TOTAL_POINTS",  # an O/U board is never a milestone
    ],
)
def test_nba_parse_player_milestone_market_type_rejects_unmapped(market_type):
    assert parse_player_milestone_market_type(market_type, league="nba") is None


def test_each_market_has_one_tab_per_state_and_a_market_type_suffix():
    for league, pregame_tabs in FD_PREGAME_TAB_MARKETS_BY_LEAGUE.items():
        parsed = {market for _, market in _STAT_SUFFIX_TO_CANONICAL_BY_LEAGUE[league]}
        tabs_by_state = {
            "pregame": pregame_tabs,
            "live": FD_LIVE_TAB_MARKETS_BY_LEAGUE.get(league, {}),
        }
        for state, tabs in tabs_by_state.items():
            seen: dict[str, str] = {}
            for tab, markets in tabs.items():
                for market in markets:
                    where = f"{league} {state}: {market} on {tab}"
                    assert market not in seen, f"{where} and {seen[market]}"
                    assert market in parsed, f"{where} has no marketType suffix"
                    seen[market] = tab
            if state == "live":
                extra = set(seen) - set(default_scrape_markets_for_league(league))
                assert not extra, f"{league}: live but not pregame {extra}"


def test_milestone_threshold_to_line():
    assert milestone_threshold_to_line(1) == 0.5
    assert milestone_threshold_to_line(3) == 2.5


def test_mlb_default_scrape_includes_all_configured_markets():
    markets = default_scrape_markets_for_league("mlb")
    assert "pitching_strikeouts" in markets
    assert "hits" in markets
    assert len(markets) == 13


def test_mlb_scrape_targets_groups_pitcher_markets_on_one_tab():
    targets = scrape_targets_for_markets(
        ["pitching_strikeouts", "hits_allowed", "earned_runs"],
        league="mlb",
        is_live=False,
    )
    assert ("pitcher-props", {"pitching_strikeouts", "hits_allowed", "earned_runs"}) in targets


@pytest.mark.parametrize("is_live, single_stat_tab", [(False, "same-game-parlay-"), (True, "live-sgp")])
def test_nba_scrape_targets_split_single_stats_and_combos(is_live, single_stat_tab):
    assert scrape_targets_for_markets(
        ["points", "pra", "threes"], league="nba", is_live=is_live
    ) == [(single_stat_tab, {"points", "threes"}), ("player-combos", {"pra"})]
