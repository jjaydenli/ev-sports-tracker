"""Multi-book sharp quote assembly and consensus."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from config.sharp_books import SHARP_BOOKS
from core.line_adjustment import (
    OUTSIDE_PRICED_LINES_REASONS,
    ResolvedSharpQuote,
    is_ev_eligible_quote,
    resolve_book_sharp_quote,
)


def load_sharp_book_weights() -> dict[str, float]:
    """
    Per-book weights for multi-book consensus (env-tunable; equal 1.0 defaults).

    When adding a sharp book, extend this dict.
    """
    from config.settings import (
        SHARP_BOOK_WEIGHTS_DK,
        SHARP_BOOK_WEIGHTS_FD,
        SHARP_BOOK_WEIGHTS_TSB,
    )

    return {
        "DraftKings": SHARP_BOOK_WEIGHTS_DK,
        "FanDuel": SHARP_BOOK_WEIGHTS_FD,
        "theScore Bet": SHARP_BOOK_WEIGHTS_TSB,
    }


def _assemble_multi_book_quote(
    *,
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
    return _consensus_sharp_quote(quotes=quotes)


def _consensus_sharp_quote(
    *,
    quotes: list[tuple[str, ResolvedSharpQuote]],
) -> ResolvedSharpQuote:
    weights = load_sharp_book_weights()
    weighted = [(quote.fair_over, weights.get(book, 1.0)) for book, quote in quotes]
    total_weight = sum(weight for _, weight in weighted)
    if total_weight <= 0:
        weighted = [(fair_over, 1.0) for fair_over, _ in weighted]
        total_weight = float(len(weighted))
    fair_over = sum(fair_over * weight for fair_over, weight in weighted) / total_weight

    milestones = [quote for _, quote in quotes if quote.ev_line_kind == "milestone"]
    return ResolvedSharpQuote(
        fair_over=fair_over,
        adjustment_method="multi_book_consensus",
        ev_line_kind="milestone" if milestones else "ou",
        per_book=tuple(
            (book, bq) for book, quote in quotes if (bq := quote.book_quote(book)) is not None
        ),
        sharp_books=tuple(book for book, _ in quotes),
        milestone_devig_method=milestones[0].milestone_devig_method if milestones else None,
        sharp_by_book=tuple((book, quote.adjustment_method) for book, quote in quotes),
        fair_over_by_book=tuple((book, quote.fair_over) for book, quote in quotes),
    )


def resolve_multi_book_sharp_quote(
    betr_prop: dict,
    dk_ou_ladder: dict[str, dict[float, dict[str, Any]]],
    fd_ou_ladder: dict[str, dict[float, dict[str, Any]]],
    *,
    normalize_player_name,
    dk_milestone_ladder: dict[str, dict[float, dict[str, Any]]] | None = None,
    fd_milestone_ladder: dict[str, dict[float, dict[str, Any]]] | None = None,
    tsb_ou_ladder: dict[str, dict[float, dict[str, Any]]] | None = None,
    tsb_milestone_ladder: dict[str, dict[float, dict[str, Any]]] | None = None,
) -> tuple[ResolvedSharpQuote | None, str | None]:
    """
    Resolve DK + FanDuel (+ optional theScore Bet) sharp prices independently per book.

    Each book prefers O/U (at the Betr line, else between two lines), else its milestone
    rungs the same way. Every book that resolves enters the average.
    """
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
        fd_milestone_ladder,
        normalize_player_name=normalize_player_name,
    )
    tsb_quote: ResolvedSharpQuote | None = None
    tsb_reason: str | None = None
    if tsb_ou_ladder is not None or tsb_milestone_ladder:
        tsb_quote, tsb_reason = resolve_book_sharp_quote(
            "theScore Bet",
            betr_prop,
            tsb_ou_ladder or {},
            tsb_milestone_ladder,
            normalize_player_name=normalize_player_name,
        )

    assembled = _assemble_multi_book_quote(
        book_quotes={
            "DraftKings": dk_quote,
            "FanDuel": fd_quote,
            "theScore Bet": tsb_quote,
        },
    )
    if assembled is not None:
        return assembled, None
    reasons = [reason for reason in (tsb_reason, fd_reason, dk_reason) if reason]
    outside_lines = next((r for r in reasons if r in OUTSIDE_PRICED_LINES_REASONS), None)
    return None, outside_lines or next(iter(reasons), "no_sharp_market")
