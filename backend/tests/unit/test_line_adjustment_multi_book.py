import json
from pathlib import Path

import pytest

from core.engine import (
    DFSSide,
    _book_odds_from_resolved,
    find_ev_opportunities,
    normalize_player_name,
)
from core.ladder_index import build_player_market_ladder
from core.line_adjustment import BookQuote, ResolvedSharpQuote
from core.multi_book_resolver import (
    _consensus_sharp_quote,
    load_sharp_book_weights,
    resolve_multi_book_sharp_quote,
)
from parsers.fd_parser import parse_fd_props
from parsers.tsb_parser import parse_tsb_props
from scrapers.sportsbooks.fd.fd_api import flatten_event_page_response
from scrapers.sportsbooks.tsb.tsb_api import (
    flatten_drawer_content,
    flatten_milestone_drawer_content,
)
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
    assert weights["theScore Bet"] == 1.0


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


def _tsb(player: str, market: str, line: float, over: int, under: int, *, main=True) -> dict:
    return {
        "sportsbook": "theScore Bet",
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
    tsb_ladder = build_player_market_ladder(
        [_tsb("Test Player", "points", 22.5, -125, -115, main=False)],
        normalize_player_name=normalize_player_name,
    )

    quote, reason = resolve_multi_book_sharp_quote(
        betr,
        dk_ladder,
        fd_ladder,
        normalize_player_name=normalize_player_name,
        tsb_ou_ladder=tsb_ladder,
    )

    assert reason is None
    assert quote is not None
    assert quote.adjustment_method == "multi_book_consensus"
    assert quote.sharp_books == ("DraftKings", "FanDuel", "theScore Bet")


def test_consensus_weights_tsb_env_override(monkeypatch):
    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_DK", 1.0)
    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_FD", 1.0)
    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_TSB", 3.0)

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
            "theScore Bet",
            ResolvedSharpQuote(
                over_odds=-105,
                under_odds=-115,
                dk_line=22.5,
                betr_line=22.5,
                adjustment_method="tsb_exact",
                corroborated=True,
                dk_main_line=22.5,
                ev_line_kind="ou",
                per_book=(
                    (
                        "theScore Bet",
                        BookQuote(
                            over_odds=-105,
                            under_odds=-115,
                            line_kind="ou",
                            line_source="tsb_exact",
                        ),
                    ),
                ),
            ),
        ),
    ]
    weighted = _consensus_sharp_quote(betr_line=22.5, quotes=quotes)

    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_TSB", 1.0)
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


@pytest.mark.parametrize(("main", "line_source"), [(True, "fd_exact"), (False, "fd_alt")])
def test_fd_only_exact_unlocks_ev_when_dk_missing(main, line_source):
    betr = [_betr("Test Player", "points", 22.5)]
    dk = [_dk("Other Player", "points", 22.5, -110, -110)]
    fd = [_fd("Test Player", "points", 22.5, -140, 120, main=main)]

    results = find_ev_opportunities(betr, dk, fanduel_props=fd)

    assert results
    assert results[0]["line_source"] == line_source
    assert results[0]["fd_over_odds"] == -140
    assert results[0]["dk_over_odds"] is None
    assert results[0]["sharp_books"] == ["FanDuel"]


def test_fourth_sharp_book_resolves_without_per_book_guard(monkeypatch):
    """Appending a 4th book to SHARP_BOOKS resolves via registry, not if/elif."""
    from config import sharp_books as sharp_books_mod
    from core.line_adjustment import resolve_book_sharp_quote

    pinnacle = sharp_books_mod.SharpBookConfig(
        "Pinnacle",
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
    dk_over, dk_under, fd_over, fd_under, tsb_over, tsb_under = (
        _book_odds_from_resolved(resolved)
    )
    assert dk_over == -130
    assert fd_over == -120
    assert tsb_over is None
    assert resolved.book_quote("DraftKings").line_kind == "ou"


def _wembanyama_fd_points() -> dict:
    payload = json.loads((_FIXTURES / "fd_event_35639109_player_points.json").read_text())
    grouped = flatten_event_page_response(payload, event_id="35639109", tab="player-points")
    return next(
        prop
        for prop in grouped
        if prop["player"] == "Victor Wembanyama" and prop["line_kind"] == "ou"
    )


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
    assert list(row["ladder_rungs"]) == ["FanDuel"]
    assert row["hit_pct_by_book"] == {"FanDuel": pytest.approx(hand_worked_pct, abs=0.005)}
    assert (row["fd_over_odds"], row["fd_under_odds"]) == (None, None)
    assert row["not_true_devig"] is False


def test_each_books_chance_is_for_the_picked_side():
    line = 28.5
    dk = [_dk("Victor Wembanyama", "points", line, 150, -200)]

    [row] = find_ev_opportunities([_betr("Victor Wembanyama", "points", line)], dk)

    under_no_vig_pct = 100 * (2 / 3) / (0.4 + 2 / 3)
    assert row["side"] == "under"
    assert row["hit_pct_by_book"] == {"DraftKings": pytest.approx(under_no_vig_pct, abs=0.005)}


def test_average_weighs_a_quoted_line_with_another_books_gap_price(monkeypatch):
    monkeypatch.setattr("config.settings.SHARP_BOOK_WEIGHTS_DK", 3.0)
    line = 28.5
    fd = [
        {**row, "event_start": _EVENT_START}
        for row in parse_fd_props([_wembanyama_fd_points()])
        if row["line"] != line
    ]
    dk = [_dk("Victor Wembanyama", "points", line, 150, -200)]
    betr = {**_betr("Victor Wembanyama", "points", line), "under_odds": None}

    [row] = find_ev_opportunities([betr], dk, fanduel_props=fd)

    dk_no_vig_pct = 100 * 0.4 / (0.4 + 2 / 3)
    fd_hand_worked_pct = 35.86
    assert row["side_hit_pct"] == pytest.approx(
        (3 * dk_no_vig_pct + fd_hand_worked_pct) / 4, abs=0.01
    )
    assert row["line_source"] == "multi_book_consensus"
    assert row["sharp_by_book"] == {"DraftKings": "exact", "FanDuel": "fd_interpolated"}
    assert row["hit_pct_by_book"] == {
        "DraftKings": pytest.approx(dk_no_vig_pct, abs=0.005),
        "FanDuel": pytest.approx(fd_hand_worked_pct, abs=0.005),
    }
    assert list(row["ladder_rungs"]) == ["FanDuel"]
    assert [rung["line"] for rung in row["ladder_rungs"]["FanDuel"]] == [27.5, 29.5]
    assert (row["dk_over_odds"], row["dk_under_odds"]) == (150, -200)
    assert (row["fd_over_odds"], row["fd_under_odds"]) == (None, None)
    assert row["not_true_devig"] is False


def _wembanyama_tsb_rows(grouped: list[dict]) -> list[dict]:
    return [
        {**row, "event_start": _EVENT_START}
        for row in parse_tsb_props(grouped)
        if row["player"] == "Victor Wembanyama"
    ]


def test_ou_line_between_rungs_does_not_move_the_gap_price():
    ou = _wembanyama_tsb_rows(
        flatten_drawer_content(
            json.loads((_FIXTURES / "tsb_nba_drawer_points_ou_pregame.json").read_text()),
            event_id="e",
            league="nba",
        )
    )
    rungs = _wembanyama_tsb_rows(
        flatten_milestone_drawer_content(
            json.loads((_FIXTURES / "tsb_nba_milestone_points_pregame.json").read_text()),
            event_id="e",
            league="nba",
            label_text="Points",
        )
    )
    assert [row["line"] for row in ou] == [30.5]
    betr = {**_betr("Victor Wembanyama", "points", 32.5), "under_odds": None}

    [with_ou] = find_ev_opportunities([betr], [], tsb_props=ou + rungs)
    [rungs_only] = find_ev_opportunities([betr], [], tsb_props=rungs)

    hand_worked_pct = 39.72
    assert with_ou["side_hit_pct"] == pytest.approx(hand_worked_pct, abs=0.005)
    assert with_ou["side_hit_pct"] == rungs_only["side_hit_pct"]
    assert with_ou["line_source"] == "milestone_interpolated"
    assert with_ou["sharp_books"] == ["theScore Bet"]


@pytest.mark.parametrize(
    "fanduel_props",
    [None, [_fd("Other Player", "points", 22.5, -110, -110)]],
    ids=["draftkings_only", "with_fanduel"],
)
def test_gap_between_ou_lines_is_priced_before_a_rung_at_the_line(fanduel_props):
    rung = {
        **_dk("Test Player", "points", 22.5, -135, 0),
        "under_odds": None,
        "line_kind": "milestone",
        "milestone_threshold": 23,
    }
    dk = [
        _dk("Test Player", "points", 20.5, -150, 120),
        rung,
        _dk("Test Player", "points", 24.5, 130, -160),
    ]
    [row] = find_ev_opportunities(
        [_betr("Test Player", "points", 22.5)], dk, fanduel_props=fanduel_props
    )
    assert row["line_source"] == "dk_interpolated"
    assert row["sharp_books"] == ["DraftKings"]
    assert row["not_true_devig"] is False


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
                "theScore Bet",
                _exact_ou_book_quote(
                    "theScore Bet", -165, 130, method="tsb_exact"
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
