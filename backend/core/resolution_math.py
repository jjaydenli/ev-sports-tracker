"""Pure probability math for line adjustment (devig, interpolation)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist

from utils.math_utils import multiplicative_devig

_STANDARD_NORMAL = NormalDist()


def _logit(probability: float) -> float:
    clamped = min(max(probability, 1e-6), 1 - 1e-6)
    return math.log(clamped / (1 - clamped))


def _inv_logit(value: float) -> float:
    return 1 / (1 + math.exp(-value))


def interpolate_fair_over(
    fair_over_by_line: dict[float, float], target_line: float, *, axis_exponent: float
) -> float:
    """Fair P(over) at a line between two priced lines.

    Capped quadratic in probit space on ``line ** axis_exponent``: the chord between the two
    neighbouring lines plus the smaller of the two three-line curvatures. ``target_line`` must
    lie strictly inside the priced lines.
    """
    lines = sorted(fair_over_by_line)
    if not lines[0] < target_line < lines[-1]:
        raise ValueError(f"line {target_line} is outside the priced lines {lines}")
    axis = [line**axis_exponent for line in lines]
    probits = [_STANDARD_NORMAL.inv_cdf(fair_over_by_line[line]) for line in lines]
    target = target_line**axis_exponent
    low = max(i for i, line in enumerate(lines[:-1]) if line < target_line)

    def slope(i: int) -> float:
        return (probits[i + 1] - probits[i]) / (axis[i + 1] - axis[i])

    curvatures = [
        (slope(i + 1) - slope(i)) / (axis[i + 2] - axis[i])
        for i in (low - 1, low)
        if i >= 0 and i + 2 < len(lines)
    ]
    if len(curvatures) == 2 and curvatures[0] * curvatures[1] > 0:
        curvature = min(curvatures, key=abs)
    elif len(curvatures) == 1:
        curvature = 0.5 * curvatures[0]
    else:
        curvature = 0.0
    monotone_cap = abs(slope(low)) / (axis[low + 1] - axis[low])
    curvature = max(-monotone_cap, min(monotone_cap, curvature))
    probit = (
        probits[low]
        + slope(low) * (target - axis[low])
        + curvature * (target - axis[low]) * (target - axis[low + 1])
    )
    return _STANDARD_NORMAL.cdf(probit)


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

