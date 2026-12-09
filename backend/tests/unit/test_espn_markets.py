from config.espn_competitions import ESPN_LEAGUE_SLATES
from config.espn_markets import (
    ESPN_DEFAULT_SCRAPE_MARKETS_BY_LEAGUE,
    ESPN_MILESTONE_LABEL_TO_MARKET,
    ESPN_OU_GROUP_TO_MARKET,
    ESPN_PROP_SECTION_SLUGS_BY_LEAGUE,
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
