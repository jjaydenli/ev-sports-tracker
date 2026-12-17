import json
from pathlib import Path

from config.espn_competitions import ESPN_LEAGUE_SLATES, extract_section_drawers
from config.espn_markets import (
    ESPN_DEFAULT_SCRAPE_MARKETS_BY_LEAGUE,
    ESPN_MILESTONE_LABEL_TO_MARKET,
    ESPN_OU_GROUP_TO_MARKET,
    ESPN_PROP_SECTION_SLUGS_BY_LEAGUE,
    canonical_market_for_drawer,
    default_scrape_markets_for_league,
    league_drawers,
)


def test_every_configured_league_has_sections_and_mapped_markets():
    mapped = set(ESPN_OU_GROUP_TO_MARKET.values()) | set(ESPN_MILESTONE_LABEL_TO_MARKET.values())
    problems = []
    for league, slate in ESPN_LEAGUE_SLATES.items():
        if not slate["canonical_url"]:
            continue
        if not ESPN_PROP_SECTION_SLUGS_BY_LEAGUE.get(league):
            problems.append(f"{league}: no prop section slugs")
        markets = ESPN_DEFAULT_SCRAPE_MARKETS_BY_LEAGUE.get(league)
        if not markets:
            problems.append(f"{league}: no default markets")
            continue
        unmapped = sorted(set(markets) - mapped)
        if unmapped:
            problems.append(f"{league}: no groupId or label maps to {unmapped}")
    assert not problems, problems


def test_nba_league_drawers_are_the_drawers_an_nba_game_lists():
    sections = json.loads(
        Path("tests/fixtures/espn_nba_event_sections.json").read_text(encoding="utf-8")
    )
    drawers = [d for section in sections.values() for d in extract_section_drawers(section)]

    def market_by_drawer(stubs: list[dict[str, str]]) -> dict[tuple[str, str], str | None]:
        return {
            (d["kind"], d["group_id"]): canonical_market_for_drawer(d) for d in stubs
        }

    configured = league_drawers("nba", default_scrape_markets_for_league("nba"))
    assert market_by_drawer(configured) == market_by_drawer(drawers)


_PER_GAME_LEAGUES = {
    "mlb": "milestone groupIds never captured; capture them when MLB returns, then drop this",
}


def test_every_league_with_markets_is_fetched_league_wide():
    problems = []
    for league, slate in ESPN_LEAGUE_SLATES.items():
        markets = ESPN_DEFAULT_SCRAPE_MARKETS_BY_LEAGUE.get(league)
        if not slate["canonical_url"] or not markets:
            continue
        league_wide = bool(league_drawers(league, markets))
        if league_wide and league in _PER_GAME_LEAGUES:
            problems.append(f"{league}: fetched league-wide now; remove it from _PER_GAME_LEAGUES")
        elif not league_wide and league not in _PER_GAME_LEAGUES:
            problems.append(
                f"{league}: falls back to the per-game fetch (~3x slower); add its milestone "
                "groupIds to ESPN_MILESTONE_GROUP_IDS_BY_LEAGUE"
            )
    assert not problems, problems
