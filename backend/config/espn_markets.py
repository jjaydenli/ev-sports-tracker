"""ESPN (TheScore Bet) per-event drawer → canonical market dispatch.

Player props live in per-event ``Section`` drawers (MLB ``pitcher-props`` /
``batter-props``; NBA ``player-points``, ``player-combos``, ...). A stat has up to two
drawers: a milestone/LIST drawer (UUID ``groupId``, labelText e.g. ``"Singles"`` or
``"Points"``) and an over/under drawer whose ``groupId`` is the literal ``"<Stat>(O/U)"``.
O/U drawers use ``selection.type`` OVER/UNDER with the line in ``selection.points.decimalPoints``.
Milestone (LIST) drawers use ``selection.name.cleanName`` of ``"N+"`` → line = N − 0.5.
Canonical names come from ``config/market_maps.py``.
"""

from __future__ import annotations

from collections.abc import Collection

# Per-event section slugs that carry player-prop drawers, per league.
ESPN_PROP_SECTION_SLUGS_BY_LEAGUE: dict[str, tuple[str, ...]] = {
    "mlb": ("pitcher-props", "batter-props"),
    "nba": (
        "player-points",
        "player-rebounds",
        "player-assists",
        "player-threes",
        "player-combos",
        "player-defense",
    ),
    # WNBA TBD until its own capture (decision 8).
    "wnba": (),
}

# Literal O/U drawer groupId -> canonical market key (identity-mapped in market_maps).
# UUID groupIds are the N+/LIST milestone drawers; those are dispatched via labelText.
ESPN_OU_GROUP_TO_MARKET: dict[str, str] = {
    "PitcherStrikeouts(O/U)": "pitching_strikeouts",
    "OutsRecorded(O/U)": "total_outs",
    "HitsAllowed(O/U)": "hits_allowed",
    "WalksAllowed(O/U)": "pitching_walks",
    "Hits(O/U)": "hits",
    "TotalBases(O/U)": "total_bases",
    "RBIs(O/U)": "rbi",
    "HomeRuns(O/U)": "home_runs",
    "Hits+Runs+RBIs(O/U)": "h+r+rbi",
    "Points(O/U)": "points",
    "Rebounds(O/U)": "rebounds",
    "Assists(O/U)": "assists",
    "3-PointersMade(O/U)": "threes",
    "Pts+Reb+Ast(O/U)": "pra",
    "Pts+Reb(O/U)": "pts+reb",
    "Pts+Ast(O/U)": "pts+ast",
    "Reb+Ast(O/U)": "reb+ast",
}

ESPN_MLB_PITCHER_OU_MARKETS: tuple[str, ...] = (
    "pitching_strikeouts",
    "total_outs",
    "hits_allowed",
    "pitching_walks",
)
ESPN_MLB_BATTER_OU_MARKETS: tuple[str, ...] = (
    "hits",
    "total_bases",
    "rbi",
    "home_runs",
    "h+r+rbi",
)
# Milestone-only MLB batter markets (no O/U drawer exists on ESPN).
ESPN_MLB_BATTER_MILESTONE_MARKETS: tuple[str, ...] = (
    "singles",
    "doubles",
    "runs",
    "stolen_bases",
)

# Milestone drawer labelText -> canonical market key.
ESPN_MILESTONE_LABEL_TO_MARKET: dict[str, str] = {
    "Singles": "singles",
    "Doubles": "doubles",
    "Runs": "runs",
    "Stolen Bases": "stolen_bases",
    "Points": "points",
    "Rebounds": "rebounds",
    "Assists": "assists",
    "3-Pointers Made": "threes",
    "Pts + Reb + Ast": "pra",
    "Pts + Reb": "pts+reb",
    "Pts + Ast": "pts+ast",
    "Reb + Ast": "reb+ast",
    "Steals": "steals",
    "Blocks": "blocks",
    "Steals + Blocks": "stl+blk",
}

ESPN_MILESTONE_GROUP_IDS_BY_LEAGUE: dict[str, dict[str, str]] = {
    "nba": {
        "Points": "545bd27d-b585-4e77-8d3b-cf02ba32f4f6",
        "Rebounds": "1c14f0f2-c041-43e7-9b23-57c17528fc59",
        "Assists": "0cc6fc04-dae2-4020-b827-4f42eab33028",
        "3-Pointers Made": "4e8538d9-2065-4122-a033-3f88fa14af7d",
        "Pts + Reb + Ast": "0842f449-8355-4c04-af51-29b577f0970c",
        "Pts + Reb": "10bf7bfc-118f-4db0-b8a7-9e79e6001194",
        "Pts + Ast": "0d43417d-4bbe-4a0e-b2b6-dcdea86fda41",
        "Reb + Ast": "e983c1eb-f6a3-440e-baaa-3657201646ee",
        "Steals": "cfc7a1c1-96f4-4941-8ee7-f048d90dbe9a",
        "Blocks": "e4e2f665-9ce0-44de-923a-c893c34b5cda",
        "Steals + Blocks": "bffa1d59-bb91-4b27-ba42-eb31a3abc89c",
    },
}

ESPN_MLB_DEFAULT_SCRAPE_MARKETS: tuple[str, ...] = (
    *ESPN_MLB_PITCHER_OU_MARKETS,
    *ESPN_MLB_BATTER_OU_MARKETS,
    *ESPN_MLB_BATTER_MILESTONE_MARKETS,
)

ESPN_NBA_DEFAULT_SCRAPE_MARKETS: tuple[str, ...] = (
    "points",
    "rebounds",
    "assists",
    "threes",
    "pra",
    "pts+reb",
    "pts+ast",
    "reb+ast",
    "steals",
    "blocks",
    "stl+blk",
)

ESPN_DEFAULT_SCRAPE_MARKETS_BY_LEAGUE: dict[str, tuple[str, ...]] = {
    "mlb": ESPN_MLB_DEFAULT_SCRAPE_MARKETS,
    "nba": ESPN_NBA_DEFAULT_SCRAPE_MARKETS,
    "wnba": (),
}


def _league_key(league: str) -> str:
    return league.lower()


def prop_section_slugs_for_league(league: str) -> tuple[str, ...]:
    """Return the per-event section slugs that hold O/U drawers for a league."""
    return ESPN_PROP_SECTION_SLUGS_BY_LEAGUE[_league_key(league)]


def default_scrape_markets_for_league(league: str) -> tuple[str, ...]:
    """Return the default canonical O/U markets to scrape for a league."""
    return ESPN_DEFAULT_SCRAPE_MARKETS_BY_LEAGUE[_league_key(league)]


def known_markets_for_league(league: str) -> frozenset[str]:
    """All canonical O/U markets ESPN can return for a league."""
    return frozenset(default_scrape_markets_for_league(league))


def is_ou_group_id(group_id: str | None) -> bool:
    """True for a literal over/under drawer groupId (``"<Stat>(O/U)"``)."""
    return bool(group_id) and group_id in ESPN_OU_GROUP_TO_MARKET


def canonical_market_for_group_id(group_id: str | None) -> str | None:
    """Map a literal O/U drawer groupId to a canonical market, else None.

    Returns None for milestone/LIST drawers (UUID groupIds) and unknown stats.
    """
    if not group_id:
        return None
    return ESPN_OU_GROUP_TO_MARKET.get(group_id)


def is_milestone_label(label_text: str | None) -> bool:
    """True for a milestone drawer labelText in ``ESPN_MILESTONE_LABEL_TO_MARKET``."""
    return bool(label_text) and label_text in ESPN_MILESTONE_LABEL_TO_MARKET


def canonical_market_for_milestone_label(label_text: str | None) -> str | None:
    """Map a milestone drawer labelText to a canonical market, else None."""
    if not label_text:
        return None
    return ESPN_MILESTONE_LABEL_TO_MARKET.get(label_text)


def canonical_market_for_drawer(drawer: dict[str, str]) -> str | None:
    """Map a drawer stub (``kind``, ``group_id``, ``label_text``) to a canonical market, else None."""
    if drawer["kind"] == "ou":
        return canonical_market_for_group_id(drawer["group_id"])
    return canonical_market_for_milestone_label(drawer["label_text"])


def league_drawers(league: str, markets: Collection[str]) -> list[dict[str, str]]:
    """Return ``{group_id, label_text, kind}`` per drawer that carries ``markets`` league-wide.

    Empty for a league whose milestone groupIds are not captured: it is scraped game by game.
    """
    milestone_ids = ESPN_MILESTONE_GROUP_IDS_BY_LEAGUE.get(_league_key(league))
    if not milestone_ids:
        return []
    return [
        {"group_id": group_id, "label_text": "", "kind": "ou"}
        for group_id, market in ESPN_OU_GROUP_TO_MARKET.items()
        if market in markets
    ] + [
        {"group_id": group_id, "label_text": label, "kind": "milestone"}
        for label, group_id in milestone_ids.items()
        if ESPN_MILESTONE_LABEL_TO_MARKET[label] in markets
    ]
