"""FanDuel event-page tab and player O/U market type mapping."""

from __future__ import annotations

import re

FD_PREGAME_SGP_TAB = "same-game-parlay-"
FD_LIVE_SGP_TAB = "live-sgp"
FD_COMBOS_TAB = "player-combos"

FD_NBA_SINGLE_STAT_MARKETS: tuple[str, ...] = ("points", "rebounds", "assists", "threes")
FD_NBA_COMBO_MARKETS: tuple[str, ...] = ("pts+reb", "pts+ast", "pra", "reb+ast")

_STAT_SUFFIX_TO_CANONICAL_NBA: tuple[tuple[str, str], ...] = (
    ("POINTS_+_REB_+_AST", "pra"),
    ("PTS_+_REB_+_AST", "pra"),
    ("POINTS_+_REBOUNDS", "pts+reb"),
    ("PTS_+_REB", "pts+reb"),
    ("POINTS_+_ASSISTS", "pts+ast"),
    ("PTS_+_AST", "pts+ast"),
    ("REBOUNDS_+_ASSISTS", "reb+ast"),
    ("REB_+_AST", "reb+ast"),
    ("MADE_3_POINT_FIELD_GOALS", "threes"),
    ("THREES", "threes"),
    ("POINTS", "points"),
    ("REBOUNDS", "rebounds"),
    ("ASSISTS", "assists"),
)

# --- MLB ---

FD_MLB_PITCHER_TAB = "pitcher-props"
FD_MLB_BATTER_TAB = "batter-props"

FD_MLB_PITCHER_OU_MARKETS: tuple[str, ...] = (
    "pitching_strikeouts",
    "earned_runs",
    "total_outs",
    "pitching_walks",
    "hits_allowed",
)

FD_MLB_BATTER_OU_MARKETS: tuple[str, ...] = (
    "hits",
    "total_bases",
    "runs",
    "rbi",
    "h+r+rbi",
    "singles",
    "doubles",
    "batting_walks",
)

_STAT_SUFFIX_TO_CANONICAL_MLB: tuple[tuple[str, str], ...] = (
    ("HITS_+_RUNS_+_RBIS", "h+r+rbi"),
    ("HITS_+_RUNS_+_RBI", "h+r+rbi"),
    ("TOTAL_BASES", "total_bases"),
    ("STRIKEOUTS", "pitching_strikeouts"),
    ("EARNED_RUNS", "earned_runs"),
    ("PITCHING_WALKS", "pitching_walks"),
    ("HITS_ALLOWED", "hits_allowed"),
    ("TOTAL_OUTS", "total_outs"),
    ("SINGLES", "singles"),
    ("DOUBLES", "doubles"),
    ("WALKS", "batting_walks"),
    ("HITS", "hits"),
    ("RUNS", "runs"),
    ("RBIS", "rbi"),
    ("RBI", "rbi"),
)

# --- Per-league registries ---

# Leagues whose milestone (N+) markets flatten from in-play pages only. Pregame NBA
# milestones are held back so pregame output is unchanged; removing "nba" turns them on.
FD_LIVE_ONLY_MILESTONE_LEAGUES: frozenset[str] = frozenset({"nba"})

FD_PREGAME_TAB_MARKETS_BY_LEAGUE: dict[str, dict[str, tuple[str, ...]]] = {
    "nba": {
        FD_PREGAME_SGP_TAB: FD_NBA_SINGLE_STAT_MARKETS,
        FD_COMBOS_TAB: FD_NBA_COMBO_MARKETS,
    },
    "mlb": {
        FD_MLB_PITCHER_TAB: FD_MLB_PITCHER_OU_MARKETS,
        FD_MLB_BATTER_TAB: FD_MLB_BATTER_OU_MARKETS,
    },
}

# A league with no entry is not scraped live.
FD_LIVE_TAB_MARKETS_BY_LEAGUE: dict[str, dict[str, tuple[str, ...]]] = {
    "nba": {
        FD_LIVE_SGP_TAB: FD_NBA_SINGLE_STAT_MARKETS,
        FD_COMBOS_TAB: FD_NBA_COMBO_MARKETS,
    },
}

_STAT_SUFFIX_TO_CANONICAL_BY_LEAGUE: dict[str, tuple[tuple[str, str], ...]] = {
    "nba": _STAT_SUFFIX_TO_CANONICAL_NBA,
    "mlb": _STAT_SUFFIX_TO_CANONICAL_MLB,
}

# PLAYER_A_TOTAL_POINTS / PLAYER_A_ALT_TOTAL_PTS_+_REB_+_AST (NBA)
FD_PLAYER_OU_MARKET_RE = re.compile(
    r"^PLAYER_[A-Z]_(?P<alt>ALT_)?TOTAL_(?P<stat>.+)$"
)

# PITCHER_C_TOTAL_STRIKEOUTS (MLB main O/U)
FD_PITCHER_OU_MARKET_RE = re.compile(
    r"^PITCHER_[A-Z]_TOTAL_(?P<stat>.+)$"
)

# BATTER_A_TOTAL_HITS (MLB batter O/U when FD offers them)
FD_BATTER_OU_MARKET_RE = re.compile(
    r"^BATTER_[A-Z]_TOTAL_(?P<stat>.+)$"
)

# TO_RECORD_2+_TOTAL_BASES / TO_RECORD_A_RUN / TO_RECORD_AN_RBI (MLB milestones)
FD_TO_RECORD_MILESTONE_RE = re.compile(
    r"^TO_RECORD_(?P<threshold>\d+)\+_(?P<stat>.+)$"
)
FD_TO_RECORD_SINGULAR_MILESTONE_RE = re.compile(
    r"^TO_RECORD_(?:A|AN)_(?P<stat>.+)$"
)
# TO_SCORE_15+_POINTS (NBA points milestones)
FD_TO_SCORE_MILESTONE_RE = re.compile(
    r"^TO_SCORE_(?P<threshold>\d+)\+_(?P<stat>.+)$"
)
# 2+_MADE_THREES (NBA threes milestones carry no TO_ prefix)
FD_MADE_THREES_MILESTONE_RE = re.compile(
    r"^(?P<threshold>\d+)\+_MADE_(?P<stat>THREES)$"
)
FD_PLAYER_TO_RECORD_HIT_RE = re.compile(r"^PLAYER_TO_RECORD_A_HIT$")
FD_PLAYER_TO_RECORD_HITS_RE = re.compile(
    r"^PLAYER_TO_RECORD_(?P<threshold>\d+)\+_HITS$"
)
FD_PLAYER_TO_RECORD_HRR_RE = re.compile(
    r"^PLAYER_TO_RECORD_(?P<threshold>\d+)\+_HITS\+RUNS\+RBIS$"
)


def _league_key(league: str) -> str:
    return league.lower()


def pregame_tab_markets_for_league(league: str = "nba") -> dict[str, tuple[str, ...]]:
    return FD_PREGAME_TAB_MARKETS_BY_LEAGUE[_league_key(league)]


def default_scrape_markets_for_league(league: str = "nba") -> tuple[str, ...]:
    tab_markets = pregame_tab_markets_for_league(league)
    return tuple(market for markets in tab_markets.values() for market in markets)


def live_tab_markets_for_league(league: str = "nba") -> dict[str, tuple[str, ...]]:
    return FD_LIVE_TAB_MARKETS_BY_LEAGUE.get(_league_key(league), {})


def milestones_are_live_only(league: str = "nba") -> bool:
    return _league_key(league) in FD_LIVE_ONLY_MILESTONE_LEAGUES


def milestone_threshold_to_line(threshold: int) -> float:
    """Map FD N+ milestone to Betr half-point line (N+ -> line N - 0.5)."""
    return float(threshold) - 0.5


def _canonical_for_stat_suffix(stat_suffix: str, *, league: str = "nba") -> str | None:
    for suffix, market in _STAT_SUFFIX_TO_CANONICAL_BY_LEAGUE[_league_key(league)]:
        if stat_suffix == suffix:
            return market
    return None


def parse_player_milestone_market_type(
    market_type: str,
    *,
    league: str = "nba",
) -> tuple[str, int] | None:
    """
    Return (canonical_market, threshold) for a FanDuel milestone (N+) marketType.

    Stat suffixes resolve through the league's suffix table, so an unmapped stat
    (double-double, steals, blocks) returns None. Also None for O/U boards, game
    lines, and leagues with no suffix table.
    """
    key = _league_key(league)
    if key not in _STAT_SUFFIX_TO_CANONICAL_BY_LEAGUE:
        return None

    text = market_type or ""

    if key == "mlb":
        match = FD_PLAYER_TO_RECORD_HIT_RE.match(text)
        if match:
            return "hits", 1

        match = FD_PLAYER_TO_RECORD_HITS_RE.match(text)
        if match:
            return "hits", int(match.group("threshold"))

        match = FD_PLAYER_TO_RECORD_HRR_RE.match(text)
        if match:
            return "h+r+rbi", int(match.group("threshold"))

    for pattern in (
        FD_TO_RECORD_MILESTONE_RE,
        FD_TO_SCORE_MILESTONE_RE,
        FD_MADE_THREES_MILESTONE_RE,
    ):
        match = pattern.match(text)
        if match:
            stat = _canonical_for_stat_suffix(match.group("stat"), league=league)
            if not stat:
                return None
            return stat, int(match.group("threshold"))

    match = FD_TO_RECORD_SINGULAR_MILESTONE_RE.match(text)
    if match:
        stat_suffix = match.group("stat")
        if stat_suffix == "RUN":
            stat_suffix = "RUNS"
        stat = _canonical_for_stat_suffix(stat_suffix, league=league)
        if not stat:
            return None
        return stat, 1

    return None


def parse_player_ou_market_type(
    market_type: str,
    *,
    league: str = "nba",
) -> tuple[str, bool] | None:
    """
    Return (canonical_market, is_alt) for a FanDuel player O/U marketType.

    Returns None for milestones, game lines, quarter props, and other non-O/U boards.
    """
    text = market_type or ""
    key = _league_key(league)

    if key == "nba":
        match = FD_PLAYER_OU_MARKET_RE.match(text)
        if not match:
            return None
        stat = _canonical_for_stat_suffix(match.group("stat"), league=league)
        if not stat:
            return None
        return stat, bool(match.group("alt"))

    for pattern in (FD_PITCHER_OU_MARKET_RE, FD_BATTER_OU_MARKET_RE):
        match = pattern.match(text)
        if not match:
            continue
        stat = _canonical_for_stat_suffix(match.group("stat"), league=league)
        if not stat:
            return None
        return stat, False

    return None


def known_markets_for_league(league: str = "nba") -> frozenset[str]:
    return frozenset(default_scrape_markets_for_league(league))
