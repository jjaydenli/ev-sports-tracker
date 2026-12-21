import math

import pytest

from config.settings import MILESTONE_CUT_DEFAULT_PREGAME, MILESTONE_CUT_SLOPE_PREGAME
from core.engine import (
    _devig_milestone_props,
    find_ev_opportunities,
    normalize_player_name,
)
from core.ladder_index import build_milestone_ladder, build_player_market_ladder
from core.line_adjustment import (
    BookQuote,
    ResolvedSharpQuote,
    is_ev_eligible_quote,
    resolve_sharp_quote,
)
from core.multi_book_resolver import _assemble_multi_book_quote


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

    quote, reason = resolve_sharp_quote(
        betr, ladder, normalize_player_name=normalize_player_name
    )

    assert reason is None
    assert quote is not None
    assert quote.adjustment_method == "dk_alt"
    assert quote.corroborated is True
    assert quote.over_odds == -105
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

    quote, reason = resolve_sharp_quote(
        betr, ladder, normalize_player_name=normalize_player_name
    )

    assert quote is None
    assert reason == "no_dk_bracket_for_interp"


def test_resolve_milestone_exact_at_betr_line():
    ou_ladder = build_player_market_ladder([], normalize_player_name=normalize_player_name)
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

    quote, reason = resolve_sharp_quote(
        betr,
        ou_ladder,
        normalize_player_name=normalize_player_name,
        milestone_ladder=milestone_ladder,
    )

    assert reason is None
    assert quote is not None
    assert quote.adjustment_method == "milestone_exact"
    assert quote.ev_line_kind == "milestone"
    assert quote.under_odds is not None
    assert quote.book_quote("DraftKings").over_odds == 110
    assert quote.over_odds != 110


def test_ou_preferred_over_milestone_when_exact_ou_exists():
    ou_ladder = build_player_market_ladder(
        [
            {
                "player": "Alex Caruso",
                "market": "steals",
                "line": 1.5,
                "over_odds": -120,
                "under_odds": -110,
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

    quote, _ = resolve_sharp_quote(
        betr,
        ou_ladder,
        normalize_player_name=normalize_player_name,
        milestone_ladder=milestone_ladder,
    )

    assert quote is not None
    assert quote.adjustment_method == "exact"
    assert quote.ev_line_kind == "ou"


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

    quote, _ = resolve_sharp_quote(
        betr,
        ou_ladder,
        normalize_player_name=normalize_player_name,
        milestone_ladder=milestone_ladder,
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

    quote, reason = resolve_sharp_quote(
        betr, ladder, normalize_player_name=normalize_player_name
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

    assert 0.5 < fair_over < 0.6154
    assert [(row["side"], row["line_source"]) for row in results] == [
        ("over", "milestone_exact")
    ]
    assert results[0]["side_hit_pct"] == pytest.approx(100 * fair_over, abs=0.005)


def test_ladder_row_carries_event_start():
    ladder = build_player_market_ladder(
        [
            {
                "player": "Test Player",
                "market": "points",
                "line": 20.5,
                "over_odds": -110,
                "under_odds": -110,
                "event_start": "2026-06-19T23:05:00.000Z",
            },
        ],
        normalize_player_name=normalize_player_name,
    )
    row = ladder["test player|points|2026-06-19T23"][20.5]
    assert row["event_start"] == "2026-06-19T23:05:00.000Z"


def test_resolved_quote_exposes_sharp_event_start():
    ladder = build_player_market_ladder(
        [
            {
                "player": "Test Player",
                "market": "points",
                "line": 20.5,
                "over_odds": -110,
                "under_odds": -110,
                "event_start": "2026-06-19T23:05:00.000Z",
            },
        ],
        normalize_player_name=normalize_player_name,
    )
    betr = {
        "player": "Test Player",
        "market": "points",
        "line": 20.5,
        "over_odds": -120,
        "under_odds": -120,
        "event_start": "2026-06-19T23:05:00.000Z",
    }
    quote, reason = resolve_sharp_quote(
        betr, ladder, normalize_player_name=normalize_player_name
    )
    assert reason is None
    assert quote is not None
    assert quote.sharp_event_start == "2026-06-19T23:05:00.000Z"


def _ou_row(player, line, over, under, *, event_start="2026-06-19T23:05:00.000Z"):
    return {
        "player": player,
        "market": "hits",
        "line": line,
        "over_odds": over,
        "under_odds": under,
        "event_start": event_start,
    }


def test_conflicting_collision_drops_pm_key_from_ladder():
    # Two distinct players collapse to one normalized name|market|hour key; their
    # same-line quotes conflict, so the whole key is dropped rather than silently
    # resolving to whichever row wrote last.
    ladder = build_player_market_ladder(
        [
            _ou_row("Will Smith", 0.5, -130, +110),
            _ou_row("Will Smith", 0.5, +140, -170),
        ],
        normalize_player_name=normalize_player_name,
    )
    assert "will smith|hits|2026-06-19T23" not in ladder

    betr = _ou_row("Will Smith", 0.5, -120, -120)
    quote, reason = resolve_sharp_quote(
        betr, ladder, normalize_player_name=normalize_player_name
    )
    assert quote is None
    assert reason == "no_dk_market"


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
    quote, reason = resolve_sharp_quote(
        betr, ladder, normalize_player_name=normalize_player_name
    )
    assert reason is None
    assert quote is not None
    assert quote.adjustment_method == "exact"


def test_is_ev_eligible_ou_ev_with_espn_milestone_display_only():
    """DK O/U EV must not be blocked by ESPN milestone in per_book (display-only)."""
    quote = ResolvedSharpQuote(
        over_odds=-114,
        under_odds=-117,
        dk_line=0.5,
        betr_line=0.5,
        adjustment_method="exact",
        corroborated=True,
        dk_main_line=0.5,
        ev_line_kind="ou",
        per_book=(
            (
                "DraftKings",
                BookQuote(
                    over_odds=-114,
                    under_odds=-117,
                    line_kind="ou",
                    line_source="exact",
                ),
            ),
            (
                "ESPN",
                BookQuote(
                    over_odds=-200,
                    under_odds=None,
                    line_kind="milestone",
                    line_source="milestone_exact",
                    milestone_one_sided=True,
                ),
            ),
        ),
    )
    assert is_ev_eligible_quote(quote)


def test_ou_ms_combo_eliminated_dk_ou_fd_milestone_still_eligible():
    dk_quote = ResolvedSharpQuote(
        over_odds=-114,
        under_odds=-117,
        dk_line=0.5,
        betr_line=0.5,
        adjustment_method="exact",
        corroborated=True,
        dk_main_line=0.5,
        ev_line_kind="ou",
        per_book=(
            (
                "DraftKings",
                BookQuote(
                    over_odds=-114,
                    under_odds=-117,
                    line_kind="ou",
                    line_source="exact",
                ),
            ),
        ),
        sharp_books=("DraftKings",),
    )
    fd_quote = ResolvedSharpQuote(
        over_odds=-165,
        under_odds=None,
        dk_line=0.5,
        betr_line=0.5,
        adjustment_method="milestone_exact",
        corroborated=False,
        dk_main_line=0.5,
        ev_line_kind="milestone",
        per_book=(
            (
                "FanDuel",
                BookQuote(
                    over_odds=-165,
                    under_odds=None,
                    line_kind="milestone",
                    line_source="milestone_exact",
                    milestone_one_sided=True,
                ),
            ),
        ),
        sharp_books=("FanDuel",),
    )
    assembled = _assemble_multi_book_quote(
        betr_line=0.5,
        book_quotes={"DraftKings": dk_quote, "FanDuel": fd_quote, "ESPN": None},
    )
    assert assembled is not None
    assert assembled.adjustment_method != "ou_ms_combo"
    assert assembled.ev_line_kind == "ou"
    assert is_ev_eligible_quote(assembled)


def test_per_book_populated_on_multi_book_assembly():
    dk_quote = ResolvedSharpQuote(
        over_odds=-130,
        under_odds=110,
        dk_line=22.5,
        betr_line=22.5,
        adjustment_method="exact",
        corroborated=True,
        dk_main_line=22.5,
        ev_line_kind="ou",
        per_book=(
            (
                "DraftKings",
                BookQuote(
                    over_odds=-130,
                    under_odds=110,
                    line_kind="ou",
                    line_source="exact",
                ),
            ),
        ),
        sharp_books=("DraftKings",),
    )
    fd_quote = ResolvedSharpQuote(
        over_odds=-120,
        under_odds=-110,
        dk_line=22.5,
        betr_line=22.5,
        adjustment_method="fd_exact",
        corroborated=True,
        dk_main_line=22.5,
        ev_line_kind="ou",
        per_book=(
            (
                "FanDuel",
                BookQuote(
                    over_odds=-120,
                    under_odds=-110,
                    line_kind="ou",
                    line_source="fd_exact",
                ),
            ),
        ),
        sharp_books=("FanDuel",),
    )
    assembled = _assemble_multi_book_quote(
        betr_line=22.5,
        book_quotes={"DraftKings": dk_quote, "FanDuel": fd_quote, "ESPN": None},
    )
    assert assembled is not None
    dk_bq = assembled.book_quote("DraftKings")
    fd_bq = assembled.book_quote("FanDuel")
    assert dk_bq is not None and dk_bq.over_odds == -130 and dk_bq.line_kind == "ou"
    assert fd_bq is not None and fd_bq.over_odds == -120 and fd_bq.line_source == "fd_exact"
    assert assembled.book_quote("ESPN") is None
