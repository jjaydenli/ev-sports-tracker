from urllib.parse import parse_qs, urlparse

from config.dk_subcategories import (
    DK_MLB_PREGAME_STAT_CATEGORIES,
    DK_NBA_PREGAME_STAT_CATEGORIES,
    DK_SUBCATEGORIES,
    PropTabs,
    build_league_events_url,
    build_markets_url,
    subcategories_for_league,
    subcategory_market_labels,
)


def _configured_registry_tabs() -> list[tuple[str, str, str, str]]:
    """Walk DK_SUBCATEGORIES independently of subcategory_market_labels (test oracle)."""
    tabs: list[tuple[str, str, str, str]] = []
    for subs in DK_SUBCATEGORIES.values():
        for state_name, state_tabs in (("pregame", subs.pregame), ("live", subs.live)):
            for kind, configured in (
                ("ou", state_tabs.configured_ou),
                ("milestone", state_tabs.configured_milestone),
            ):
                for market, sid in configured.items():
                    tabs.append((state_name, kind, market, sid))
    return tabs


def test_build_markets_url_matches_captured_points_request():
    url = build_markets_url("34183767", DK_NBA_PREGAME_STAT_CATEGORIES["points"])
    parsed = urlparse(url)
    params = parse_qs(parsed.query)

    assert parsed.path.endswith("/event/eventSubcategory/v1/markets")
    assert params["isBatchable"] == ["false"]
    assert params["templateVars"] == ["34183767"]
    assert params["entity"] == ["markets"]
    assert (
        params["marketsQuery"][0]
        == "$filter=eventId eq '34183767' AND clientMetadata/subCategoryId eq '12488' "
        "AND tags/all(t: t ne 'SportcastBetBuilder')"
    )


def test_wnba_binary_milestone_tabs_stay_unwired():
    """double-double/triple-double ids are confirmed but deliberately not wired.

    DK quotes these Yes-only with no numeric threshold, so
    ``_parse_milestone_threshold`` returns None for every selection and the tab
    yields zero rows. Verified live 2026-08-04 on event 34473297: id 13762
    returns 11 double-double markets with real odds, all of which are dropped.
    Wiring them needs implicit-threshold parsing plus a pricing decision for
    single-rung ladders, so this guard fails if an id is added back without it.
    Ids stay recorded in docs/betting_odds/draftkings.md.
    """
    wnba = subcategories_for_league("wnba")
    for state, tabs in (("pregame", wnba.pregame), ("live", wnba.live)):
        for market in ("double-double", "triple-double"):
            assert market not in tabs.milestone, (
                f"{state} milestone tab {market!r} is wired but DK serves it "
                "Yes-only; see docs/betting_odds/draftkings.md"
            )


def test_mlb_pitcher_milestone_tabs_stay_strikeouts_only():
    """Pitcher milestone tabs other than strikeouts stay unwired.

    DK labels them "X or Fewer", which the milestone parser drops, so a wired
    tab fetches cleanly and yields zero rows. Their ids stay in
    docs/betting_odds/mlb.md (DK-only table) until the parser handles them.
    """
    x_or_fewer = {"earned_runs", "hits_allowed", "pitching_walks", "total_outs", "h+bb+er"}
    mlb = subcategories_for_league("mlb")
    for state, tabs in (("pregame", mlb.pregame), ("live", mlb.live)):
        wired = sorted(x_or_fewer & tabs.milestone.keys())
        assert not wired, (
            f"{state} MLB milestone tabs {wired} are wired but DK labels them "
            "'X or Fewer'; see docs/betting_odds/mlb.md"
        )


def test_subcategories_for_league_unknown_falls_back_to_nba():
    assert subcategories_for_league("xfl") is subcategories_for_league("nba")


def test_subcategories_for_league_is_case_insensitive():
    assert subcategories_for_league("MLB").pregame.ou is DK_MLB_PREGAME_STAT_CATEGORIES


def test_build_league_events_url_matches_captured_nba_request():
    url = build_league_events_url("42648", "4511")
    params = parse_qs(urlparse(url).query)

    assert params["isBatchable"] == ["false"]
    assert params["templateVars"] == ["42648"]
    assert params["include"] == ["Events"]
    assert params["entity"] == ["events"]
    assert (
        params["eventsQuery"][0]
        == "$filter=leagueId eq '42648' "
        "AND clientMetadata/Subcategories/any(s: s/Id eq '4511')"
    )
    assert (
        params["marketsQuery"][0]
        == "$filter=clientMetadata/subCategoryId eq '4511' "
        "AND tags/all(t: t ne 'SportcastBetBuilder')"
    )


def test_nba_live_ids_agree_with_independently_captured_wnba_ids():
    # Oracle: the WNBA ids came from a separate capture (2026-08-04) three months
    # before NBA's, so a mistyped NBA id cannot match by accident. NBA-only markets
    # have no second capture; live discovery re-checks those.
    nba, wnba = (subcategories_for_league(league).live for league in ("nba", "wnba"))
    assert wnba.configured_ou.items() <= nba.configured_ou.items()
    assert wnba.configured_milestone.items() <= nba.configured_milestone.items()


def test_prop_tabs_configured_drops_none_and_tbd():
    tabs = PropTabs(
        ou={"a": "1", "b": None, "c": "TBD", "d": "2"},
        milestone={"x": None, "y": "9"},
    )
    assert tabs.configured_ou == {"a": "1", "d": "2"}
    assert tabs.configured_milestone == {"y": "9"}


def test_subcategory_labels_match_registry_position():
    labels = subcategory_market_labels()
    for state, kind, market, sid in _configured_registry_tabs():
        assert labels[sid] == f"{state}:{kind}:{market}"


def test_no_subcategory_id_maps_to_conflicting_meanings():
    meanings_by_id: dict[str, set[tuple[str, str, str]]] = {}
    for state, kind, market, sid in _configured_registry_tabs():
        meanings_by_id.setdefault(sid, set()).add((state, kind, market))
    for sid, meanings in meanings_by_id.items():
        assert len(meanings) == 1, f"{sid} maps to {meanings}"
