"""Align Sportsbook prices to Betr lines via exact alt or interpolation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from config.sharp_books import SHARP_BOOK_BY_NAME
from core.ladder_index import (
    _event_start_from_row,
    build_player_market_key,
)
from core.resolution_math import (
    _fair_probs_from_odds,
    _odds_from_fair_probs,
    interpolate_fair_over,
)
from utils.math_utils import american_to_implied, multiplicative_devig

LineKind = Literal["ou", "milestone"]

# Sharp quotes eligible for +EV ranking.
EV_ELIGIBLE_ADJUSTMENT_METHODS: frozenset[str] = frozenset(
    {
        "exact",
        "dk_alt",
        "dk_interpolated",
        "fd_exact",
        "fd_alt",
        "fd_interpolated",
        "espn_exact",
        "espn_alt",
        "espn_interpolated",
        "milestone_exact",
        "milestone_interpolated",
        "multi_book_consensus",
    }
)

OUTSIDE_PRICED_LINES_REASONS: frozenset[str] = frozenset(
    {"no_dk_bracket_for_interp", "no_milestone_bracket"}
)


@dataclass(frozen=True)
class BookQuote:
    over_odds: int | None
    under_odds: int | None
    line_kind: LineKind
    line_source: str | None
    milestone_one_sided: bool = False


@dataclass(frozen=True)
class ResolvedSharpQuote:
    """Sharp-book prices aligned to the Betr target line."""

    over_odds: int
    under_odds: int | None
    dk_line: float
    betr_line: float
    adjustment_method: str
    corroborated: bool
    dk_main_line: float | None
    ev_line_kind: LineKind = "ou"
    per_book: tuple[tuple[str, BookQuote], ...] = ()
    sharp_books: tuple[str, ...] = ()
    milestone_devig_method: str | None = None
    sharp_by_book: tuple[tuple[str, str], ...] = ()
    fair_over_by_book: tuple[tuple[str, float], ...] = ()
    sharp_event_start: str | None = None
    fair_over: float | None = None
    fair_under: float | None = None

    def book_quote(self, book: str) -> BookQuote | None:
        return next((bq for b, bq in self.per_book if b == book), None)


def is_ev_eligible_quote(quote: ResolvedSharpQuote) -> bool:
    """True when the sharp quote is eligible for +EV ranking."""
    return quote.adjustment_method in EV_ELIGIBLE_ADJUSTMENT_METHODS


def fair_probs_from_resolved(resolved: ResolvedSharpQuote) -> tuple[float, float]:
    if resolved.fair_over is not None and resolved.fair_under is not None:
        return resolved.fair_over, resolved.fair_under
    if resolved.under_odds is None:
        fair_over = american_to_implied(resolved.over_odds)
        return fair_over, 1.0 - fair_over
    return multiplicative_devig(resolved.over_odds, resolved.under_odds)


def book_prefix(book: str) -> str:
    return {"DraftKings": "dk", "FanDuel": "fd", "ESPN": "espn"}.get(book, book.lower())


def _exact_ou_method(book: str, is_alt: bool) -> str:
    if book == "DraftKings" and not is_alt:
        return "exact"
    return f"{book_prefix(book)}_{'alt' if is_alt else 'exact'}"


def _no_market_reason(book: str) -> str:
    return f"no_{book_prefix(book)}_market"


def _fair_over_between_lines(
    betr_prop: dict, fair_over_by_line: dict[float, float]
) -> float | None:
    from config import settings

    target_line = float(betr_prop["line"])
    if not min(fair_over_by_line) < target_line < max(fair_over_by_line):
        return None
    return interpolate_fair_over(
        fair_over_by_line,
        target_line,
        axis_exponent=settings.LINE_AXIS_EXPONENT_BY_MARKET.get(
            betr_prop["market"], settings.LINE_AXIS_EXPONENT
        ),
    )


def _resolve_ou_ladder(
    betr_prop: dict,
    ladder: dict[str, dict[float, dict[str, Any]]],
    *,
    book: str,
    normalize_player_name,
) -> tuple[ResolvedSharpQuote | None, str | None]:
    target_line = float(betr_prop["line"])
    pm_key = build_player_market_key(
        betr_prop, normalize_player_name=normalize_player_name
    )
    lines = ladder.get(pm_key)
    if not lines:
        return None, _no_market_reason(book)

    main_lines = sorted(
        line for line, row in lines.items() if row.get("is_main_line", True)
    )
    dk_main_line = main_lines[0] if main_lines else None

    if target_line in lines:
        row = lines[target_line]
        method = _exact_ou_method(book, not row.get("is_main_line", True))
        bq = BookQuote(
            over_odds=row["over_odds"],
            under_odds=row["under_odds"],
            line_kind="ou",
            line_source=method,
        )
        return (
            ResolvedSharpQuote(
                over_odds=row["over_odds"],
                under_odds=row["under_odds"],
                dk_line=target_line,
                betr_line=target_line,
                adjustment_method=method,
                corroborated=True,
                dk_main_line=dk_main_line,
                ev_line_kind="ou",
                per_book=((book, bq),),
                sharp_books=(book,),
                sharp_event_start=_event_start_from_row(row),
            ),
            None,
        )

    fair_over = _fair_over_between_lines(
        betr_prop,
        {
            line: _fair_probs_from_odds(row["over_odds"], row["under_odds"])[0]
            for line, row in lines.items()
        },
    )
    if fair_over is not None:
        method = f"{book_prefix(book)}_interpolated"
        over_odds, under_odds = _odds_from_fair_probs(fair_over, 1.0 - fair_over)
        bq = BookQuote(
            over_odds=None,
            under_odds=None,
            line_kind="ou",
            line_source=method,
        )
        return (
            ResolvedSharpQuote(
                over_odds=over_odds,
                under_odds=under_odds,
                dk_line=target_line,
                betr_line=target_line,
                adjustment_method=method,
                corroborated=True,
                dk_main_line=dk_main_line,
                ev_line_kind="ou",
                per_book=((book, bq),),
                sharp_books=(book,),
                sharp_event_start=_event_start_from_row(next(iter(lines.values()))),
                fair_over=fair_over,
                fair_under=1.0 - fair_over,
            ),
            None,
        )

    # No bracketing pair — only a single-sided anchor. Extrapolating from one point
    # with no real second price to fit a slope to produced unvalidated, sometimes
    # backwards prices; refuse to guess.
    return None, "no_dk_bracket_for_interp"


def _resolve_milestone_ladder(
    betr_prop: dict,
    ladder: dict[str, dict[float, dict[str, Any]]],
    *,
    normalize_player_name,
) -> tuple[ResolvedSharpQuote | None, str | None]:
    """Resolve using milestone (N+) over-only lines."""
    target_line = float(betr_prop["line"])
    pm_key = build_player_market_key(
        betr_prop, normalize_player_name=normalize_player_name
    )
    lines = ladder.get(pm_key)
    if not lines:
        return None, "no_dk_market"

    main_lines = sorted(
        line for line, row in lines.items() if row.get("is_main_line", True)
    )
    dk_main_line = main_lines[0] if main_lines else None

    if target_line in lines:
        row = lines[target_line]
        source_book = row.get("sportsbook", "DraftKings")
        fair_over = row["fair_over"]
        devigged_over, devigged_under = _odds_from_fair_probs(fair_over, 1.0 - fair_over)
        raw_over = int(row["over_odds"])
        bq = BookQuote(
            over_odds=raw_over,
            under_odds=None,
            line_kind="milestone",
            line_source="milestone_exact",
            milestone_one_sided=True,
        )
        return (
            ResolvedSharpQuote(
                over_odds=devigged_over,
                under_odds=devigged_under,
                dk_line=target_line,
                betr_line=target_line,
                adjustment_method="milestone_exact",
                corroborated=False,
                dk_main_line=dk_main_line,
                ev_line_kind="milestone",
                per_book=((source_book, bq),),
                sharp_books=(source_book,),
                milestone_devig_method=row["milestone_devig_method"],
                sharp_event_start=_event_start_from_row(row),
                fair_over=fair_over,
                fair_under=1.0 - fair_over,
            ),
            None,
        )

    fair_over = _fair_over_between_lines(
        betr_prop, {line: row["fair_over"] for line, row in lines.items()}
    )
    if fair_over is not None:
        row = next(iter(lines.values()))
        source_book = row.get("sportsbook", "DraftKings")
        over_odds, under_odds = _odds_from_fair_probs(fair_over, 1.0 - fair_over)
        bq = BookQuote(
            over_odds=None,
            under_odds=None,
            line_kind="milestone",
            line_source="milestone_interpolated",
        )
        return (
            ResolvedSharpQuote(
                over_odds=over_odds,
                under_odds=under_odds,
                dk_line=target_line,
                betr_line=target_line,
                adjustment_method="milestone_interpolated",
                corroborated=False,
                dk_main_line=dk_main_line,
                ev_line_kind="milestone",
                per_book=((source_book, bq),),
                sharp_books=(source_book,),
                milestone_devig_method=row["milestone_devig_method"],
                sharp_event_start=_event_start_from_row(row),
                fair_over=fair_over,
                fair_under=1.0 - fair_over,
            ),
            None,
        )

    # No bracketing pair — only a single-sided anchor. Milestone thresholds decay as
    # a survival curve, not linearly; extrapolating one rung from a single anchor with
    # no slope estimate is unvalidated guessing.
    return None, "no_milestone_bracket"


def resolve_sharp_quote(
    betr_prop: dict,
    ou_ladder: dict[str, dict[float, dict[str, Any]]],
    *,
    normalize_player_name,
    milestone_ladder: dict[str, dict[float, dict[str, Any]]] | None = None,
) -> tuple[ResolvedSharpQuote | None, str | None]:
    """
    Resolve DK prices for a Betr prop.

    Prefers true O/U lines; falls back to milestone (N+) when O/U is missing.
    """
    ou_quote, ou_reason = _resolve_ou_ladder(
        betr_prop,
        ou_ladder,
        book="DraftKings",
        normalize_player_name=normalize_player_name,
    )

    if milestone_ladder and ou_quote is None:
        assert milestone_ladder is not None
        milestone_quote, milestone_reason = _resolve_milestone_ladder(
            betr_prop,
            milestone_ladder,
            normalize_player_name=normalize_player_name,
        )
        if milestone_quote is not None:
            return milestone_quote, None
        if ou_quote is None:
            return None, milestone_reason or ou_reason

    if ou_quote is not None:
        return ou_quote, None
    return None, ou_reason or "no_dk_market"


def resolve_book_sharp_quote(
    book: str,
    betr_prop: dict,
    ou_ladder: dict[str, dict[float, dict[str, Any]]],
    milestone_ladder: dict[str, dict[float, dict[str, Any]]] | None,
    *,
    normalize_player_name,
) -> tuple[ResolvedSharpQuote | None, str | None]:
    """Resolve one sharp book: O/U first, milestone when O/U is missing."""
    cfg = SHARP_BOOK_BY_NAME.get(book)
    if cfg is None:
        return None, f"unknown_book_{book}"

    ou_quote, ou_reason = _resolve_ou_ladder(
        betr_prop,
        ou_ladder,
        book=book,
        normalize_player_name=normalize_player_name,
    )

    if (
        cfg.milestone_fallback
        and milestone_ladder
        and ou_quote is None
    ):
        assert milestone_ladder is not None
        milestone_quote, milestone_reason = _resolve_milestone_ladder(
            betr_prop,
            milestone_ladder,
            normalize_player_name=normalize_player_name,
        )
        if milestone_quote is not None:
            return milestone_quote, None
        if ou_quote is None:
            return None, milestone_reason or ou_reason
    if ou_quote is not None:
        return ou_quote, None
    return None, ou_reason or _no_market_reason(book)
