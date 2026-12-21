"""Property-based tests for pure numeric functions using Hypothesis.

Invariants only — no engine behaviour changes implied.
"""

from __future__ import annotations

from hypothesis import assume, given, settings
from hypothesis import strategies as st

from config.settings import MILESTONE_CUT_MIN_SHARED_LINES, MILESTONE_CUT_SLOPE_LIVE
from core.flat_line import adjusted_breakeven_probability
from core.line_adjustment import BookQuote, ResolvedSharpQuote
from core.multi_book_resolver import _consensus_sharp_quote
from core.resolution_math import (
    MilestoneCut,
    _interp_logit,
    _inv_logit,
    _logit,
    apply_milestone_cut,
    measure_milestone_cut,
)
from utils.math_utils import (
    american_to_implied,
    implied_to_american,
    multiplicative_devig,
)

# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

_american_odds = st.one_of(
    st.integers(min_value=-10_000, max_value=-101),
    # Exclude +100: american_to_implied(100) = 0.5, but implied_to_american(0.5) = -100 (off by 200).
    # +100 and -100 both encode 50%; round-trip across the ±boundary is undefined.
    st.integers(min_value=101, max_value=10_000),
)

_prob = st.floats(min_value=1e-4, max_value=1 - 1e-4)

_push_prob = st.floats(min_value=0.0, max_value=0.5, allow_nan=False)

_breakeven = st.floats(min_value=0.01, max_value=0.98, allow_nan=False)


# ---------------------------------------------------------------------------
# multiplicative_devig
# ---------------------------------------------------------------------------


@given(_american_odds, _american_odds)
@settings(max_examples=500)
def test_multiplicative_devig_sums_to_one(over: int, under: int) -> None:
    fair_over, fair_under = multiplicative_devig(over, under)
    assert abs(fair_over + fair_under - 1.0) < 1e-9


@given(_american_odds, _american_odds)
@settings(max_examples=500)
def test_multiplicative_devig_both_in_unit_interval(over: int, under: int) -> None:
    fair_over, fair_under = multiplicative_devig(over, under)
    assert 0.0 <= fair_over <= 1.0
    assert 0.0 <= fair_under <= 1.0


# ---------------------------------------------------------------------------
# american_to_implied / implied_to_american round-trip
# ---------------------------------------------------------------------------


@given(_american_odds)
@settings(max_examples=500)
def test_american_round_trip(odds: int) -> None:
    """implied_to_american(american_to_implied(odds)) ≈ odds within ±1."""
    prob = american_to_implied(odds)
    recovered = implied_to_american(prob)
    # American odds are integers; round-trip may differ by ±1 due to rounding.
    assert abs(recovered - odds) <= 1


@given(_prob)
@settings(max_examples=500)
def test_implied_round_trip(prob: float) -> None:
    """american_to_implied(implied_to_american(p)) ≈ p within tolerance."""
    odds = implied_to_american(prob)
    recovered = american_to_implied(odds)
    assert abs(recovered - prob) < 0.005


# ---------------------------------------------------------------------------
# _logit / _inv_logit round-trip
# ---------------------------------------------------------------------------


@given(_prob)
@settings(max_examples=500)
def test_logit_round_trip(p: float) -> None:
    """_inv_logit(_logit(p)) ≈ p."""
    assert abs(_inv_logit(_logit(p)) - p) < 1e-9


@given(_prob)
@settings(max_examples=500)
def test_inv_logit_round_trip(p: float) -> None:
    """_logit(_inv_logit(logit(p))) round-trips logit space."""
    logit_val = _logit(p)
    assert abs(_logit(_inv_logit(logit_val)) - logit_val) < 1e-9


# ---------------------------------------------------------------------------
# _interp_logit — monotonic and bounded between anchors
# ---------------------------------------------------------------------------


@given(
    st.floats(min_value=0.05, max_value=0.45, allow_nan=False),
    st.floats(min_value=0.55, max_value=0.95, allow_nan=False),
    st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
)
@settings(max_examples=500)
def test_interp_logit_bounded_between_anchors(
    p_low: float, p_high: float, weight_high: float
) -> None:
    """Result is always between p_low and p_high (within floating-point epsilon)."""
    result = _interp_logit(p_low, p_high, weight_high)
    assert (p_low - 1e-10) <= result <= (p_high + 1e-10)


@given(
    st.floats(min_value=0.05, max_value=0.45, allow_nan=False),
    st.floats(min_value=0.55, max_value=0.95, allow_nan=False),
)
@settings(max_examples=500)
def test_interp_logit_monotonic_in_weight(p_low: float, p_high: float) -> None:
    """Higher weight_high → higher result (monotonically increasing in weight)."""
    r0 = _interp_logit(p_low, p_high, 0.0)
    r_half = _interp_logit(p_low, p_high, 0.5)
    r1 = _interp_logit(p_low, p_high, 1.0)
    assert r0 <= r_half <= r1


# ---------------------------------------------------------------------------
# adjusted_breakeven_probability
# ---------------------------------------------------------------------------


@given(_breakeven, st.sampled_from(["points", "rebounds", "assists", "hits", "threes"]))
@settings(max_examples=500)
def test_adjusted_breakeven_ge_raw(base: float, market: str) -> None:
    """Push adjustment can only raise the required win probability."""
    result = adjusted_breakeven_probability(base, market)
    assert result >= base


@given(_breakeven, st.sampled_from(["points", "rebounds", "assists", "hits", "threes"]))
@settings(max_examples=500)
def test_adjusted_breakeven_le_099(base: float, market: str) -> None:
    """Adjusted breakeven is capped at 0.99."""
    result = adjusted_breakeven_probability(base, market)
    assert result <= 0.99


@given(_breakeven)
@settings(max_examples=300)
def test_adjusted_breakeven_monotonic_in_push_prob(base: float) -> None:
    """Higher push probability → equal or higher adjusted breakeven (real function)."""
    # points push_prob=0.05 < rebounds push_prob=0.08 per PUSH_PROBABILITY_BY_MARKET
    result_low = adjusted_breakeven_probability(base, "points")
    result_high = adjusted_breakeven_probability(base, "rebounds")
    assert result_low <= result_high


_cut_offset = st.floats(min_value=-0.5, max_value=0.5, allow_nan=False)
_cut_slope = st.floats(min_value=0.8, max_value=1.3, allow_nan=False)


@given(_american_odds, _cut_offset, _cut_slope)
@settings(max_examples=300)
def test_milestone_cut_fair_over_in_unit_interval(odds: int, a: float, b: float) -> None:
    fair_over = apply_milestone_cut(american_to_implied(odds), MilestoneCut(a, b, 0, True))
    assert 0.0 <= fair_over <= 1.0


@given(_american_odds, _american_odds, _cut_offset, _cut_slope)
@settings(max_examples=300)
def test_milestone_cut_monotone_in_raw(odds1: int, odds2: int, a: float, b: float) -> None:
    raw1, raw2 = sorted((american_to_implied(odds1), american_to_implied(odds2)))
    cut = MilestoneCut(a, b, 0, True)
    assert apply_milestone_cut(raw1, cut) <= apply_milestone_cut(raw2, cut)


@given(
    st.lists(
        st.floats(min_value=0.05, max_value=0.95, allow_nan=False),
        min_size=MILESTONE_CUT_MIN_SHARED_LINES,
        max_size=60,
    ),
    _cut_offset,
)
@settings(max_examples=200)
def test_measure_milestone_cut_recovers_the_offset_rungs_were_built_with(fairs: list[float], a: float) -> None:
    b = MILESTONE_CUT_SLOPE_LIVE
    pairs = [(_inv_logit(a + b * _logit(fair)), fair) for fair in fairs]
    cut = measure_milestone_cut(pairs, is_live=True)
    assert cut.measured
    assert abs(cut.a - a) < 1e-9
    for raw, fair in pairs:
        assert abs(apply_milestone_cut(raw, cut) - fair) < 1e-9


# ---------------------------------------------------------------------------
# consensus fair_over precision (multi-book)
# ---------------------------------------------------------------------------


def _consensus_two_book_quote(
    book1_over: int,
    book1_under: int,
    book2_over: int,
    book2_under: int,
) -> ResolvedSharpQuote:
    line = 22.5
    return _consensus_sharp_quote(
        betr_line=line,
        quotes=[
            (
                "DraftKings",
                ResolvedSharpQuote(
                    over_odds=book1_over,
                    under_odds=book1_under,
                    dk_line=line,
                    betr_line=line,
                    adjustment_method="exact",
                    corroborated=True,
                    dk_main_line=line,
                    ev_line_kind="ou",
                    per_book=(
                        (
                            "DraftKings",
                            BookQuote(
                                over_odds=book1_over,
                                under_odds=book1_under,
                                line_kind="ou",
                                line_source="exact",
                            ),
                        ),
                    ),
                ),
            ),
            (
                "ESPN",
                ResolvedSharpQuote(
                    over_odds=book2_over,
                    under_odds=book2_under,
                    dk_line=line,
                    betr_line=line,
                    adjustment_method="espn_exact",
                    corroborated=True,
                    dk_main_line=line,
                    ev_line_kind="ou",
                    per_book=(
                        (
                            "ESPN",
                            BookQuote(
                                over_odds=book2_over,
                                under_odds=book2_under,
                                line_kind="ou",
                                line_source="espn_exact",
                            ),
                        ),
                    ),
                ),
            ),
        ],
    )


@given(_american_odds, _american_odds, _american_odds, _american_odds)
@settings(max_examples=300)
def test_consensus_fair_over_injective_across_dk_books(
    dk1_over: int,
    dk1_under: int,
    dk2_over: int,
    dk2_under: int,
) -> None:
    """Distinct DK de-vigged fair probs → distinct consensus fair_over floats."""
    fair_dk1, _ = multiplicative_devig(dk1_over, dk1_under)
    fair_dk2, _ = multiplicative_devig(dk2_over, dk2_under)
    assume(abs(fair_dk1 - fair_dk2) > 1e-9)

    espn_over, espn_under = -115, -115
    c1 = _consensus_two_book_quote(dk1_over, dk1_under, espn_over, espn_under)
    c2 = _consensus_two_book_quote(dk2_over, dk2_under, espn_over, espn_under)
    assert c1.fair_over is not None
    assert c2.fair_over is not None
    assert abs(c1.fair_over - c2.fair_over) > 1e-9
