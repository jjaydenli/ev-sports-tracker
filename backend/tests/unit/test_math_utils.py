import pytest

from core.resolution_math import interpolate_fair_over
from utils.math_utils import (
    BETR_STANDARD_BREAKEVEN_ODDS,
    american_to_implied,
    calculate_ev,
    calculate_ev_percent,
    decimal_to_american,
    implied_prob_to_pct,
    implied_to_american,
    multiplicative_devig,
)


def test_american_to_implied_negative_odds():
    assert american_to_implied(-120) == pytest.approx(0.5454545, rel=1e-4)


def test_american_to_implied_positive_odds():
    assert american_to_implied(100) == 0.5


def test_multiplicative_devig_removes_vig():
    fair_over, fair_under = multiplicative_devig(-110, -110)

    assert fair_over == pytest.approx(0.5, rel=1e-4)
    assert fair_under == pytest.approx(0.5, rel=1e-4)
    assert fair_over + fair_under == pytest.approx(1.0, rel=1e-4)


def test_calculate_ev_positive_edge():
    breakeven = american_to_implied(BETR_STANDARD_BREAKEVEN_ODDS)
    fair_over, _ = multiplicative_devig(-140, 120)

    assert calculate_ev(fair_over, breakeven) > 0
    assert calculate_ev_percent(fair_over, breakeven) == pytest.approx(
        calculate_ev(fair_over, breakeven) * 100
    )


def test_implied_prob_to_pct():
    assert implied_prob_to_pct(0.5604) == 56.04
    assert implied_prob_to_pct(american_to_implied(-120)) == 54.55


def test_implied_to_american_round_trip():
    odds = -111
    prob = american_to_implied(odds)
    assert implied_to_american(prob) == odds


# ---------------------------------------------------------------------------
# Phase 9 — known-answer edge tables
# ---------------------------------------------------------------------------

# american_to_implied — exact formula checks across range including extremes
@pytest.mark.parametrize(
    "odds,expected",
    [
        (-100, 0.5),
        (+100, 0.5),
        (-110, 110 / 210),
        (-120, 120 / 220),
        (-200, 200 / 300),
        (+200, 100 / 300),
        (-10_000, 10_000 / 10_100),   # extreme negative → near-1
        (+10_000, 100 / 10_100),       # extreme positive → near-0
    ],
)
def test_american_to_implied_known_values(odds: int, expected: float) -> None:
    assert american_to_implied(odds) == pytest.approx(expected, rel=1e-9)


# implied_to_american — exact round-trip at representative odds
@pytest.mark.parametrize("odds", [-200, -150, -120, -110, -105, 105, 110, 120, 150, 200])
def test_implied_to_american_table_round_trip(odds: int) -> None:
    assert implied_to_american(american_to_implied(odds)) == odds


# implied_to_american — boundary raises on out-of-range prob
@pytest.mark.parametrize("prob", [0.0, 1.0, -0.001, 1.001])
def test_implied_to_american_invalid_raises(prob: float) -> None:
    with pytest.raises(ValueError):
        implied_to_american(prob)


# decimal_to_american — known values and fallback on bad input
@pytest.mark.parametrize(
    "decimal_price,expected",
    [
        (2.0, 100),       # even money
        (3.0, 200),       # +200
        (1.5, -200),      # -200
        (1.25, -400),     # -400
        (2.5, 150),       # +150
    ],
)
def test_decimal_to_american_known_values(decimal_price: float, expected: int) -> None:
    assert decimal_to_american(decimal_price) == expected


def test_decimal_to_american_invalid_returns_fallback() -> None:
    assert decimal_to_american("not-a-number") == BETR_STANDARD_BREAKEVEN_ODDS
    assert decimal_to_american(1.0) == BETR_STANDARD_BREAKEVEN_ODDS  # ≤1.0 is invalid


# multiplicative_devig — known-answer table
@pytest.mark.parametrize(
    "over_odds,under_odds",
    [
        (-110, -110),    # balanced
        (-120, +100),    # slight over-lean
        (-200, +170),    # heavy favourite
        (-105, -115),    # typical juice spread
    ],
)
def test_multiplicative_devig_sums_to_one_table(over_odds: int, under_odds: int) -> None:
    fair_over, fair_under = multiplicative_devig(over_odds, under_odds)
    assert fair_over + fair_under == pytest.approx(1.0, rel=1e-9)
    assert 0.0 < fair_over < 1.0
    assert 0.0 < fair_under < 1.0


def test_multiplicative_devig_exact_symmetric() -> None:
    fair_over, fair_under = multiplicative_devig(-110, -110)
    assert fair_over == pytest.approx(0.5, rel=1e-9)
    assert fair_under == pytest.approx(0.5, rel=1e-9)


def test_multiplicative_devig_exact_asymmetric() -> None:
    # -200/+170: over implied = 2/3, under implied = 100/270
    o_imp = 200 / 300
    u_imp = 100 / 270
    total = o_imp + u_imp
    fair_over, fair_under = multiplicative_devig(-200, 170)
    assert fair_over == pytest.approx(o_imp / total, rel=1e-9)
    assert fair_under == pytest.approx(u_imp / total, rel=1e-9)


# calculate_ev — sign boundary (zero crossing)
def test_calculate_ev_zero_at_breakeven() -> None:
    breakeven = american_to_implied(BETR_STANDARD_BREAKEVEN_ODDS)
    assert calculate_ev(breakeven, breakeven) == pytest.approx(0.0, abs=1e-12)


def test_calculate_ev_positive_just_above_breakeven() -> None:
    breakeven = american_to_implied(BETR_STANDARD_BREAKEVEN_ODDS)
    assert calculate_ev(breakeven + 0.001, breakeven) > 0


def test_calculate_ev_negative_just_below_breakeven() -> None:
    breakeven = american_to_implied(BETR_STANDARD_BREAKEVEN_ODDS)
    assert calculate_ev(breakeven - 0.001, breakeven) < 0


_WIGGINS_LIVE_POINTS = {
    7.5: 0.8688, 9.5: 0.7079, 11.5: 0.4974, 14.5: 0.2494, 17.5: 0.1173, 19.5: 0.0740,
}
_KLAY_LIVE_THREES = {0.5: 0.8127, 1.5: 0.5163, 3.5: 0.1332, 4.5: 0.0690, 5.5: 0.0385}


@pytest.mark.parametrize(
    ("ladder", "line", "axis_exponent", "expected"),
    [
        pytest.param(_WIGGINS_LIVE_POINTS, 8.5, 0.15, 0.795527, id="end-gap-half-curvature"),
        pytest.param(_WIGGINS_LIVE_POINTS, 10.5, 0.15, 0.602239, id="opposite-bends-chord"),
        pytest.param(_WIGGINS_LIVE_POINTS, 13.5, 0.15, 0.319101, id="same-bends-smaller"),
        pytest.param(_KLAY_LIVE_THREES, 2.5, 0.5, 0.276008, id="threes-axis"),
    ],
)
def test_interpolate_fair_over_matches_hand_worked_lagrange_parabolas(
    ladder, line, axis_exponent, expected
):
    assert interpolate_fair_over(ladder, line, axis_exponent=axis_exponent) == pytest.approx(
        expected, abs=1e-6
    )


@pytest.mark.parametrize("line", [6.5, 7.5, 19.5, 20.5])
def test_interpolate_fair_over_refuses_a_line_not_inside_the_ladder(line):
    with pytest.raises(ValueError, match="outside the priced lines"):
        interpolate_fair_over(_WIGGINS_LIVE_POINTS, line, axis_exponent=0.15)
