"""Pure probability math for line adjustment (logit, devig, interpolation)."""

from __future__ import annotations

import math
from dataclasses import dataclass

from utils.math_utils import multiplicative_devig


def _logit(probability: float) -> float:
    clamped = min(max(probability, 1e-6), 1 - 1e-6)
    return math.log(clamped / (1 - clamped))


def _inv_logit(value: float) -> float:
    return 1 / (1 + math.exp(-value))


def _interp_logit(p_low: float, p_high: float, weight_high: float) -> float:
    """Linear interpolation in logit space; weight_high=1 -> p_high."""
    weight_high = min(max(weight_high, 0.0), 1.0)
    low = _logit(p_low)
    high = _logit(p_high)
    return _inv_logit((1 - weight_high) * low + weight_high * high)


@dataclass(frozen=True)
class MilestoneCut:
    """Affine logit de-vig for one book and game state: logit(fair) = (logit(raw) - a) / b."""

    a: float
    b: float
    shared_lines: int
    measured: bool

    @property
    def even_price_probability(self) -> float:
        return _inv_logit(self.a)

    @property
    def devig_method(self) -> str:
        return "affine_measured" if self.measured else "affine_default"


def measure_milestone_cut(
    shared_pairs: list[tuple[float, float]], *, is_live: bool
) -> MilestoneCut:
    """Fit `a` from (raw rung P(over), same-book O/U no-vig P(over)) pairs at shared lines.

    Below the configured minimum pair count, `a` is the configured default.
    """
    from config import settings

    b = settings.MILESTONE_CUT_SLOPE_LIVE if is_live else settings.MILESTONE_CUT_SLOPE_PREGAME
    if len(shared_pairs) < settings.MILESTONE_CUT_MIN_SHARED_LINES:
        default_a = (
            settings.MILESTONE_CUT_DEFAULT_LIVE
            if is_live
            else settings.MILESTONE_CUT_DEFAULT_PREGAME
        )
        return MilestoneCut(default_a, b, len(shared_pairs), measured=False)
    a = sum(_logit(raw) - b * _logit(no_vig) for raw, no_vig in shared_pairs) / len(
        shared_pairs
    )
    return MilestoneCut(a, b, len(shared_pairs), measured=True)


def apply_milestone_cut(raw_over: float, cut: MilestoneCut) -> float:
    """Fair P(over) of a milestone rung from its raw implied P(over)."""
    return _inv_logit((_logit(raw_over) - cut.a) / cut.b)


def _fair_probs_from_odds(over_odds: int, under_odds: int) -> tuple[float, float]:
    return multiplicative_devig(over_odds, under_odds)


def _odds_from_fair_probs(fair_over: float, fair_under: float) -> tuple[int, int]:
    from utils.math_utils import implied_to_american

    return implied_to_american(fair_over), implied_to_american(fair_under)

