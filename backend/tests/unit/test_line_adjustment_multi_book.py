import json
from pathlib import Path

import pytest

from core.engine import (
    DFSSide,
    _book_odds_from_resolved,
    _devig_milestone_props,
    find_ev_opportunities,
    normalize_player_name,
)
from core.ladder_index import build_milestone_ladders, build_player_market_ladder
from core.line_adjustment import BookQuote, ResolvedSharpQuote
from core.multi_book_resolver import (
    _consensus_sharp_quote,
    load_sharp_book_weights,
    resolve_multi_book_sharp_quote,
)
from parsers.espn_parser import parse_espn_props
from parsers.fd_parser import parse_fd_props
from scrapers.sportsbooks.espn_api import (
    flatten_drawer_content,
    flatten_milestone_drawer_content,
)
from scrapers.sportsbooks.fd_api import flatten_event_page_response
from utils.math_utils import american_to_implied

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

_EVENT_START = "2026-06-19T23:00:00.000Z"


def _betr(player: str, market: str, line: float) -> dict:
    return {
        "sportsbook": "Betr",
        "player": player,
        "market": market,
        "line": line,
        "over_odds": -120,
        "under_odds": -120,
        "event_start": _EVENT_START,
    }


def _dk(player: str, market: str, line: float, over: int, under: int, *, main=True) -> dict:
    return {
        "sportsbook": "DraftKings",
        "player": player,
        "market": market,
        "line": line,
        "over_odds": over,
        "under_odds": under,
        "is_main_line": main,
        "event_start": _EVENT_START,
    }


def _fd(player: str, market: str, line: float, over: int, under: int, *, main=True) -> dict:
    return {
        "sportsbook": "FanDuel",
        "player": player,
        "market": market,
        "line": line,
        "over_odds": over,
        "under_odds": under,
        "is_main_line": main,
        "event_start": _EVENT_START,
    }


def test_load_sharp_book_weights_defaults():
    weights = load_sharp_book_weights()
    assert weights["DraftKings"] == 1.0
    assert weights["FanDuel"] == 1.0
    assert weights["ESPN"] == 1.0


def test_consensus_weights_skew_toward_heavier_book(monkeypatch):
    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_DK", 3.0)
    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_FD", 1.0)

    dk_quote = ResolvedSharpQuote(
        over_odds=-200,
        under_odds=170,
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
                    over_odds=-200,
                    under_odds=170,
                    line_kind="ou",
                    line_source="exact",
                ),
            ),
        ),
    )
    fd_quote = ResolvedSharpQuote(
        over_odds=-110,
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
                    over_odds=-110,
                    under_odds=-110,
                    line_kind="ou",
                    line_source="fd_exact",
                ),
            ),
        ),
    )

    weighted = _consensus_sharp_quote(
        betr_line=22.5,
        quotes=[("DraftKings", dk_quote), ("FanDuel", fd_quote)],
    )

    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_DK", 1.0)
    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_FD", 1.0)
    baseline = _consensus_sharp_quote(
        betr_line=22.5,
        quotes=[("DraftKings", dk_quote), ("FanDuel", fd_quote)],
    )

    assert weighted.over_odds != baseline.over_odds


def _espn(player: str, market: str, line: float, over: int, under: int, *, main=True) -> dict:
    return {
        "sportsbook": "ESPN",
        "player": player,
        "market": market,
        "line": line,
        "over_odds": over,
        "under_odds": under,
        "is_main_line": main,
        "event_start": _EVENT_START,
    }


def test_three_book_consensus_when_all_exact():
    betr = _betr("Test Player", "points", 22.5)
    dk_ladder = build_player_market_ladder(
        [_dk("Test Player", "points", 22.5, -130, 110, main=False)],
        normalize_player_name=normalize_player_name,
    )
    fd_ladder = build_player_market_ladder(
        [_fd("Test Player", "points", 22.5, -120, -110, main=False)],
        normalize_player_name=normalize_player_name,
    )
    espn_ladder = build_player_market_ladder(
        [_espn("Test Player", "points", 22.5, -125, -115, main=False)],
        normalize_player_name=normalize_player_name,
    )

    quote, reason = resolve_multi_book_sharp_quote(
        betr,
        dk_ladder,
        fd_ladder,
        normalize_player_name=normalize_player_name,
        espn_ou_ladder=espn_ladder,
    )

    assert reason is None
    assert quote is not None
    assert quote.adjustment_method == "multi_book_consensus"
    assert quote.sharp_books == ("DraftKings", "FanDuel", "ESPN")


def test_consensus_weights_espn_env_override(monkeypatch):
    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_DK", 1.0)
    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_FD", 1.0)
    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_ESPN", 3.0)

    quotes = [
        (
            "DraftKings",
            ResolvedSharpQuote(
                over_odds=-200,
                under_odds=170,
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
                            over_odds=-200,
                            under_odds=170,
                            line_kind="ou",
                            line_source="exact",
                        ),
                    ),
                ),
            ),
        ),
        (
            "FanDuel",
            ResolvedSharpQuote(
                over_odds=-110,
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
                            over_odds=-110,
                            under_odds=-110,
                            line_kind="ou",
                            line_source="fd_exact",
                        ),
                    ),
                ),
            ),
        ),
        (
            "ESPN",
            ResolvedSharpQuote(
                over_odds=-105,
                under_odds=-115,
                dk_line=22.5,
                betr_line=22.5,
                adjustment_method="espn_exact",
                corroborated=True,
                dk_main_line=22.5,
                ev_line_kind="ou",
                per_book=(
                    (
                        "ESPN",
                        BookQuote(
                            over_odds=-105,
                            under_odds=-115,
                            line_kind="ou",
                            line_source="espn_exact",
                        ),
                    ),
                ),
            ),
        ),
    ]
    weighted = _consensus_sharp_quote(betr_line=22.5, quotes=quotes)

    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_ESPN", 1.0)
    baseline = _consensus_sharp_quote(betr_line=22.5, quotes=quotes)

    assert weighted.over_odds != baseline.over_odds


def test_multi_book_consensus_when_both_exact_at_betr_line():
    betr = _betr("Test Player", "points", 22.5)
    dk_ladder = build_player_market_ladder(
        [_dk("Test Player", "points", 22.5, -130, 110, main=False)],
        normalize_player_name=normalize_player_name,
    )
    fd_ladder = build_player_market_ladder(
        [_fd("Test Player", "points", 22.5, -120, -110, main=False)],
        normalize_player_name=normalize_player_name,
    )

    quote, reason = resolve_multi_book_sharp_quote(
        betr,
        dk_ladder,
        fd_ladder,
        normalize_player_name=normalize_player_name,
    )

    assert reason is None
    assert quote is not None
    assert quote.adjustment_method == "multi_book_consensus"
    assert quote.sharp_books == ("DraftKings", "FanDuel")
    assert quote.book_quote("DraftKings").over_odds == -130
    assert quote.book_quote("FanDuel").over_odds == -120


def test_fd_exact_preferred_over_dk_interpolation():
    betr = _betr("Test Player", "points", 22.5)
    dk_props = [
        _dk("Test Player", "points", 20.5, -110, -110),
        _dk("Test Player", "points", 24.5, -110, -110),
    ]
    dk_ladder = build_player_market_ladder(
        dk_props, normalize_player_name=normalize_player_name
    )
    fd_ladder = build_player_market_ladder(
        [_fd("Test Player", "points", 22.5, -115, -115, main=False)],
        normalize_player_name=normalize_player_name,
    )

    quote, _ = resolve_multi_book_sharp_quote(
        betr,
        dk_ladder,
        fd_ladder,
        normalize_player_name=normalize_player_name,
    )

    assert quote is not None
    assert quote.adjustment_method == "dk_interpolated"
    assert quote.book_quote("DraftKings") is not None
    assert quote.book_quote("FanDuel").over_odds == -115


def test_fd_only_exact_unlocks_ev_when_dk_missing():
    betr = [_betr("Test Player", "points", 22.5)]
    dk = [_dk("Other Player", "points", 22.5, -110, -110)]
    fd = [_fd("Test Player", "points", 22.5, -140, 120, main=False)]

    results = find_ev_opportunities(betr, dk, fanduel_props=fd)

    assert results
    assert results[0]["line_source"] == "fd_alt"
    assert results[0]["fd_over_odds"] == -140
    assert results[0]["dk_over_odds"] is None
    assert results[0]["sharp_books"] == ["FanDuel"]


def test_dk_ou_plus_fd_milestone_assembles_one_combo_quote():
    betr = _betr("Junior Perez", "h+r+rbi", 0.5)
    dk_ladder = build_player_market_ladder(
        [_dk("Junior Perez", "h+r+rbi", 0.5, -114, -117)],
        normalize_player_name=normalize_player_name,
    )
    fd_ladder = build_player_market_ladder([], normalize_player_name=normalize_player_name)
    fd_ms = build_milestone_ladders(
        _devig_milestone_props([
            {
                "player": "Junior Perez",
                "market": "h+r+rbi",
                "line": 0.5,
                "line_kind": "milestone",
                "milestone_threshold": 1,
                "over_odds": -165,
                "sportsbook": "FanDuel",
                "event_start": _EVENT_START,
            }
        ])[0],
        normalize_player_name=normalize_player_name,
    )

    quote, reason = resolve_multi_book_sharp_quote(
        betr,
        dk_ladder,
        fd_ladder,
        normalize_player_name=normalize_player_name,
        fd_milestone_ladder=fd_ms.get("FanDuel"),
    )

    assert reason is None
    assert quote is not None
    assert quote.adjustment_method != "ou_ms_combo"
    assert quote.adjustment_method == "exact"
    assert quote.book_quote("DraftKings").over_odds == -114
    assert quote.book_quote("DraftKings").under_odds == -117
    assert quote.book_quote("FanDuel").over_odds == -165
    assert quote.book_quote("FanDuel").under_odds is None
    assert quote.book_quote("FanDuel").milestone_one_sided is True
    assert quote.over_odds == -114
    assert quote.under_odds == -117


def test_fourth_sharp_book_resolves_without_per_book_guard(monkeypatch):
    """Appending a 4th book to SHARP_BOOKS resolves via registry, not if/elif."""
    from config import sharp_books as sharp_books_mod
    from core.line_adjustment import resolve_book_sharp_quote

    pinnacle = sharp_books_mod.SharpBookConfig(
        "Pinnacle",
        ev_priority=4,
        milestone_fallback=False,
    )
    monkeypatch.setattr(
        "core.line_adjustment.SHARP_BOOK_BY_NAME",
        {**sharp_books_mod.SHARP_BOOK_BY_NAME, pinnacle.name: pinnacle},
    )

    ladder = build_player_market_ladder(
        [
            {
                "player": "Test Player",
                "market": "points",
                "line": 22.5,
                "over_odds": -110,
                "under_odds": -110,
                "sportsbook": "Pinnacle",
                "event_start": _EVENT_START,
            }
        ],
        normalize_player_name=normalize_player_name,
    )
    betr = _betr("Test Player", "points", 22.5)
    quote, reason = resolve_book_sharp_quote(
        "Pinnacle",
        betr,
        ladder,
        None,
        normalize_player_name=normalize_player_name,
    )
    assert reason is None
    assert quote is not None
    assert quote.book_quote("Pinnacle") is not None


def test_dfs_side_name_in_output():
    betr = [_betr("Test Player", "points", 22.5)]
    dk = [_dk("Test Player", "points", 22.5, -140, 120, main=False)]
    results = find_ev_opportunities(
        betr,
        dk,
        dfs_side=DFSSide("PrizePicks", -120),
    )
    assert results
    assert all(row["dfs_sportsbook"] == "PrizePicks" for row in results)


def test_book_odds_from_resolved_preserves_output_keys():
    resolved = ResolvedSharpQuote(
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
        sharp_books=("DraftKings", "FanDuel"),
    )
    dk_over, dk_under, fd_over, fd_under, espn_over, espn_under = (
        _book_odds_from_resolved(resolved)
    )
    assert dk_over == -130
    assert fd_over == -120
    assert espn_over is None
    assert resolved.book_quote("DraftKings").line_kind == "ou"


def _wembanyama_fd_points() -> dict:
    payload = json.loads((_FIXTURES / "fd_event_35639109_player_points.json").read_text())
    grouped = flatten_event_page_response(payload, event_id="35639109", tab="player-points")
    return next(prop for prop in grouped if prop["player"] == "Victor Wembanyama")


def test_fanduel_ladder_prices_a_hidden_line_from_its_neighbours():
    hidden_line = 28.5
    fd = [
        {**row, "event_start": _EVENT_START}
        for row in parse_fd_props([_wembanyama_fd_points()])
        if row["line"] != hidden_line
    ]
    betr = {**_betr("Victor Wembanyama", "points", hidden_line), "under_odds": None}

    [row] = find_ev_opportunities([betr], [], fanduel_props=fd)

    hand_worked_pct = 35.86
    assert row["side_hit_pct"] == pytest.approx(hand_worked_pct, abs=0.005)
    assert row["line_source"] == "fd_interpolated"
    assert row["sharp_books"] == ["FanDuel"]
    assert row["sharp_by_book"] == {"FanDuel": "fd_interpolated"}
    assert (row["fd_over_odds"], row["fd_under_odds"]) == (None, None)
    assert row["not_true_devig"] is False


def _wembanyama_espn_rows(grouped: list[dict]) -> list[dict]:
    return [
        {**row, "event_start": _EVENT_START}
        for row in parse_espn_props(grouped)
        if row["player"] == "Victor Wembanyama"
    ]


def test_ou_line_between_rungs_does_not_move_the_gap_price():
    ou = _wembanyama_espn_rows(
        flatten_drawer_content(
            json.loads((_FIXTURES / "espn_nba_drawer_points_ou_pregame.json").read_text()),
            event_id="e",
            league="nba",
        )
    )
    rungs = _wembanyama_espn_rows(
        flatten_milestone_drawer_content(
            json.loads((_FIXTURES / "espn_nba_milestone_points_pregame.json").read_text()),
            event_id="e",
            league="nba",
            label_text="Points",
        )
    )
    assert [row["line"] for row in ou] == [30.5]
    betr = {**_betr("Victor Wembanyama", "points", 32.5), "under_odds": None}

    [with_ou] = find_ev_opportunities([betr], [], espn_props=ou + rungs)
    [rungs_only] = find_ev_opportunities([betr], [], espn_props=rungs)

    hand_worked_pct = 39.72
    assert with_ou["side_hit_pct"] == pytest.approx(hand_worked_pct, abs=0.005)
    assert with_ou["side_hit_pct"] == rungs_only["side_hit_pct"]
    assert with_ou["line_source"] == "milestone_interpolated"
    assert with_ou["sharp_books"] == ["ESPN"]


def test_interpolated_line_shows_no_book_price():
    dk = [
        _dk("Test Player", "points", 20.5, -150, 120),
        _dk("Test Player", "points", 24.5, 130, -160),
    ]
    [row] = find_ev_opportunities([_betr("Test Player", "points", 22.5)], dk)
    assert row["line_source"] == "dk_interpolated"
    assert row["sharp_books"] == ["DraftKings"]
    assert (row["dk_over_odds"], row["dk_under_odds"]) == (None, None)


def _exact_ou_book_quote(
    book: str,
    over: int,
    under: int,
    *,
    method: str,
    line: float = 3.5,
) -> ResolvedSharpQuote:
    return ResolvedSharpQuote(
        over_odds=over,
        under_odds=under,
        dk_line=line,
        betr_line=line,
        adjustment_method=method,
        corroborated=True,
        dk_main_line=line,
        ev_line_kind="ou",
        per_book=(
            (
                book,
                BookQuote(
                    over_odds=over,
                    under_odds=under,
                    line_kind="ou",
                    line_source=method,
                ),
            ),
        ),
    )


def _mlb_bases_consensus(*, dk_over: int, dk_under: int) -> ResolvedSharpQuote:
    """DK + ESPN exact O/U at 3.5 bases — Sullivan/Carrigg bug repro odds."""
    return _consensus_sharp_quote(
        betr_line=3.5,
        quotes=[
            (
                "DraftKings",
                _exact_ou_book_quote(
                    "DraftKings", dk_over, dk_under, method="exact"
                ),
            ),
            (
                "ESPN",
                _exact_ou_book_quote(
                    "ESPN", -165, 130, method="espn_exact"
                ),
            ),
        ],
    )


def test_consensus_preserves_distinct_fair_over_for_different_dk_odds():
    """Regression: Sullivan vs Carrigg DK prices must not collapse to one fair_over."""
    sullivan = _mlb_bases_consensus(dk_over=-165, dk_under=125)
    carrigg = _mlb_bases_consensus(dk_over=-170, dk_under=125)
    assert sullivan.fair_over is not None
    assert carrigg.fair_over is not None
    assert abs(sullivan.fair_over - carrigg.fair_over) > 1e-6


@pytest.mark.parametrize(
    "row_name,dk_over,dk_under",
    [
        ("sullivan", -165, 125),
        ("carrigg", -170, 125),
    ],
)
def test_consensus_fair_over_not_equal_to_round_tripped_odds(
    row_name: str, dk_over: int, dk_under: int
) -> None:
    """Carried float must differ from american_to_implied(whole-cent consensus odds)."""
    consensus = _mlb_bases_consensus(dk_over=dk_over, dk_under=dk_under)
    assert consensus.fair_over is not None
    assert consensus.fair_over != american_to_implied(consensus.over_odds)
