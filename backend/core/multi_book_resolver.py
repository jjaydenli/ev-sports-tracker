"""Multi-book sharp quote assembly and consensus."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from config.sharp_books import SHARP_BOOKS
from core.line_adjustment import (
    OUTSIDE_PRICED_LINES_REASONS,
    ResolvedSharpQuote,
    fair_probs_from_resolved,
    is_ev_eligible_quote,
    resolve_book_sharp_quote,
)
from core.resolution_math import _odds_from_fair_probs


def load_sharp_book_weights() -> dict[str, float]:
    """
    Per-book weights for multi-book consensus (env-tunable; equal 1.0 defaults).

    When adding a sharp book, extend this dict.
    """
    from config.settings import (
        SHARP_BOOK_WEIGHTS_DK,
        SHARP_BOOK_WEIGHTS_ESPN,
        SHARP_BOOK_WEIGHTS_FD,
    )

    return {
        "DraftKings": SHARP_BOOK_WEIGHTS_DK,
        "FanDuel": SHARP_BOOK_WEIGHTS_FD,
        "ESPN": SHARP_BOOK_WEIGHTS_ESPN,
    }


def _assemble_multi_book_quote(
    *,
    betr_line: float,
    book_quotes: dict[str, ResolvedSharpQuote | None],
) -> ResolvedSharpQuote | None:
    quotes = [
        (cfg.name, quote)
        for cfg in SHARP_BOOKS
        if (quote := book_quotes.get(cfg.name)) is not None and is_ev_eligible_quote(quote)
    ]
    if not quotes:
        return None
    if len(quotes) == 1:
        [(book, quote)] = quotes
        return replace(quote, sharp_by_book=((book, quote.adjustment_method),))
    return _consensus_sharp_quote(betr_line=betr_line, quotes=quotes)


def _consensus_sharp_quote(
    *,
    betr_line: float,
    quotes: list[tuple[str, ResolvedSharpQuote]],
) -> ResolvedSharpQuote:
    weights = load_sharp_book_weights()
    fair_pairs = [
        (*fair_probs_from_resolved(quote), weights.get(book, 1.0)) for book, quote in quotes
    ]
    total_weight = sum(weight for _, _, weight in fair_pairs)
    if total_weight <= 0:
        total_weight = float(len(fair_pairs))
        fair_pairs = [(over, under, 1.0) for over, under, _ in fair_pairs]
    fair_over = sum(over * weight for over, _, weight in fair_pairs) / total_weight
    fair_under = sum(under * weight for _, under, weight in fair_pairs) / total_weight
    norm = fair_over + fair_under
    if norm > 0:
        fair_over /= norm
        fair_under /= norm
    over_odds, under_odds = _odds_from_fair_probs(fair_over, fair_under)

    milestones = [quote for _, quote in quotes if quote.ev_line_kind == "milestone"]
    return ResolvedSharpQuote(
        over_odds=over_odds,
        under_odds=under_odds,
        dk_line=betr_line,
        betr_line=betr_line,
        adjustment_method="multi_book_consensus",
        corroborated=True,
        dk_main_line=quotes[0][1].dk_main_line,
        ev_line_kind="milestone" if milestones else "ou",
        per_book=tuple(
            (book, bq) for book, quote in quotes if (bq := quote.book_quote(book)) is not None
        ),
        sharp_books=tuple(book for book, _ in quotes),
        milestone_devig_method=milestones[0].milestone_devig_method if milestones else None,
        sharp_by_book=tuple((book, quote.adjustment_method) for book, quote in quotes),
        fair_over_by_book=tuple(
            (book, over) for (book, _), (over, _, _) in zip(quotes, fair_pairs, strict=True)
        ),
        sharp_event_start=next(
            (quote.sharp_event_start for _, quote in quotes if quote.sharp_event_start), None
        ),
        fair_over=fair_over,
        fair_under=fair_under,
    )


def resolve_multi_book_sharp_quote(
    betr_prop: dict,
    dk_ou_ladder: dict[str, dict[float, dict[str, Any]]],
    fd_ou_ladder: dict[str, dict[float, dict[str, Any]]],
    *,
    normalize_player_name,
    dk_milestone_ladder: dict[str, dict[float, dict[str, Any]]] | None = None,
    fd_milestone_ladder: dict[str, dict[float, dict[str, Any]]] | None = None,
    espn_ou_ladder: dict[str, dict[float, dict[str, Any]]] | None = None,
    espn_milestone_ladder: dict[str, dict[float, dict[str, Any]]] | None = None,
) -> tuple[ResolvedSharpQuote | None, str | None]:
    """
    Resolve DK + FanDuel (+ optional ESPN) sharp prices independently per book.

    Each book prefers O/U (at the Betr line, else between two lines), else its milestone
    rungs the same way. Every book that resolves enters the average.
    """
    fd_ms = fd_milestone_ladder if fd_milestone_ladder is not None else {}
    dk_quote, dk_reason = resolve_book_sharp_quote(
        "DraftKings",
        betr_prop,
        dk_ou_ladder,
        dk_milestone_ladder,
        normalize_player_name=normalize_player_name,
    )
    fd_quote, fd_reason = resolve_book_sharp_quote(
        "FanDuel",
        betr_prop,
        fd_ou_ladder,
        fd_ms or None,
        normalize_player_name=normalize_player_name,
    )
    espn_ms = espn_milestone_ladder if espn_milestone_ladder is not None else {}
    espn_quote: ResolvedSharpQuote | None = None
    espn_reason: str | None = None
    if espn_ou_ladder is not None or espn_milestone_ladder:
        espn_quote, espn_reason = resolve_book_sharp_quote(
            "ESPN",
            betr_prop,
            espn_ou_ladder or {},
            espn_ms or None,
            normalize_player_name=normalize_player_name,
        )

    target_line = float(betr_prop["line"])
    assembled = _assemble_multi_book_quote(
        betr_line=target_line,
        book_quotes={
            "DraftKings": dk_quote,
            "FanDuel": fd_quote,
            "ESPN": espn_quote,
        },
    )
    if assembled is not None:
        return assembled, None
    reasons = [reason for reason in (espn_reason, fd_reason, dk_reason) if reason]
    outside_lines = next((r for r in reasons if r in OUTSIDE_PRICED_LINES_REASONS), None)
    return None, outside_lines or next(iter(reasons), "no_sharp_market")
