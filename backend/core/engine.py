"""Cross-book EV comparison for Betr (DFS) vs DraftKings (sharp)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import cache

from loguru import logger

from config.market_maps import O05_EQUIVALENT_MARKETS
from core.flat_line import (
    adjusted_breakeven_probability,
    is_flat_line,
    line_kind,
)
from core.ladder_index import (
    build_match_context_key,
    build_milestone_ladders,
    build_player_market_ladder,
    merge_milestone_ladders,
    nearest_ladder_rungs,
)
from core.ladder_index import (
    build_player_market_key as build_scoped_player_market_key,
)
from core.line_adjustment import (
    OUTSIDE_PRICED_LINES_REASONS,
    ResolvedSharpQuote,
    fair_probs_from_resolved,
    is_ev_eligible_quote,
    resolve_book_sharp_quote,
)
from core.multi_book_resolver import resolve_multi_book_sharp_quote
from core.resolution_math import (
    MilestoneCut,
    apply_milestone_cut,
    measure_milestone_cut,
)
from utils.math_utils import (
    BETR_STANDARD_BREAKEVEN_ODDS,
    american_to_implied,
    calculate_ev,
    calculate_ev_percent,
    implied_prob_to_pct,
    implied_to_american,
    multiplicative_devig,
)

DEFAULT_SHARP_SPORTSBOOK = "DraftKings"

_NAME_PUNCTUATION = str.maketrans({".": None, "'": None, "’": None, "-": " "})
_NAME_SUFFIX = re.compile(r" (jr|sr|ii|iii|iv)$")


@dataclass(frozen=True)
class DFSSide:
    name: str
    breakeven_odds: int


BETR = DFSSide(name="Betr", breakeven_odds=BETR_STANDARD_BREAKEVEN_ODDS)


def _book_field(book: str, field: str, resolved: ResolvedSharpQuote):
    bq = resolved.book_quote(book)
    if bq is None:
        return "ou" if field == "line_kind" else (False if field == "milestone_one_sided" else None)
    if field == "line_kind":
        return bq.line_kind
    if field == "milestone_one_sided":
        return bq.milestone_one_sided
    if field == "line_source":
        return bq.line_source
    if field == "over_odds":
        return bq.over_odds
    if field == "under_odds":
        return bq.under_odds
    raise ValueError(f"unknown book field: {field}")


def _book_odds_from_resolved(
    resolved: ResolvedSharpQuote,
) -> tuple[int | None, int | None, int | None, int | None, int | None, int | None]:
    dk_over = _book_field("DraftKings", "over_odds", resolved)
    dk_under = _book_field("DraftKings", "under_odds", resolved)
    fd_over = _book_field("FanDuel", "over_odds", resolved)
    fd_under = _book_field("FanDuel", "under_odds", resolved)
    tsb_over = _book_field("theScore Bet", "over_odds", resolved)
    tsb_under = _book_field("theScore Bet", "under_odds", resolved)
    return dk_over, dk_under, fd_over, fd_under, tsb_over, tsb_under


@cache
def normalize_player_name(name: str) -> str:
    """Return the name as compared across books, never for display.

    Ignores case, accents, dots, apostrophes, hyphens and a trailing Jr, Sr, II, III or IV.
    """
    decomposed = unicodedata.normalize("NFKD", name)
    unaccented = "".join(char for char in decomposed if not unicodedata.combining(char))
    words = unaccented.lower().translate(_NAME_PUNCTUATION).split()
    return _NAME_SUFFIX.sub("", " ".join(words))


def _same_player(name: str, other: str) -> bool:
    first, _, last = name.partition(" ")
    other_first, _, other_last = other.partition(" ")
    return last == other_last and (first.startswith(other_first) or other_first.startswith(first))


def use_betr_names(betr_props: list[dict], book_props: list[dict]) -> None:
    """Rename a book's players in place to Betr's spelling when one first name shortens the other.

    A player both sides already list is left alone, as is one that fits several Betr players.
    """
    betr_names = {normalize_player_name(prop["player"]): prop["player"] for prop in betr_props}
    book_names = {normalize_player_name(prop["player"]) for prop in book_props}
    only_on_betr = betr_names.keys() - book_names

    renames = {}
    for book_name in book_names - betr_names.keys():
        matches = [name for name in only_on_betr if _same_player(name, book_name)]
        if len(matches) == 1:
            renames[book_name] = betr_names[matches[0]]

    for prop in book_props:
        name = normalize_player_name(prop["player"])
        prop["player"] = renames.get(name, prop["player"])


def build_prop_key(prop: dict) -> str:
    """Build a stable lookup key for cross-book matching."""
    player = normalize_player_name(prop["player"])
    market = prop["market"]
    line = prop["line"]
    key = f"{player}|{market}|{line}"
    league = prop.get("league")
    if league:
        key = f"{key}|{str(league).upper()}"
    return key


def build_player_market_key(prop: dict) -> str:
    """Player + market key (line-agnostic), with optional game/live scope."""
    return build_scoped_player_market_key(
        prop, normalize_player_name=normalize_player_name
    )


def index_by_match_context(props: list[dict]) -> dict[str, list[dict]]:
    """Group rows under their match-context key, input order kept, rows not copied."""
    index: dict[str, list[dict]] = {}
    for prop in props:
        key = build_match_context_key(prop, normalize_player_name=normalize_player_name)
        index.setdefault(key, []).append(prop)
    return index


def _filter_sharp_props_by_match_context(
    betr_prop: dict,
    index: dict[str, list[dict]],
) -> list[dict]:
    betr_market = betr_prop["market"]
    native = index.get(
        build_match_context_key(betr_prop, normalize_player_name=normalize_player_name),
        [],
    )
    if betr_market not in O05_EQUIVALENT_MARKETS or float(betr_prop["line"]) != 0.5:
        return native
    if any(float(prop["line"]) == 0.5 for prop in native):
        return native

    (other_market,) = O05_EQUIVALENT_MARKETS - {betr_market}
    other_key = build_match_context_key(
        {**betr_prop, "market": other_market},
        normalize_player_name=normalize_player_name,
    )
    borrowed = [
        {**prop, "market": betr_market}
        for prop in index.get(other_key, [])
        if float(prop.get("line", -1)) == 0.5
    ]
    return native + borrowed


def _drop_same_named_players(book_props: list[dict]) -> list[dict]:
    if len({prop.get("event_id") for prop in book_props}) < 2:
        return book_props
    first = book_props[0]
    logger.warning(
        "same-named players in two games, dropping book={book} player={player} market={market}",
        book=first.get("sportsbook", DEFAULT_SHARP_SPORTSBOOK),
        player=first["player"],
        market=first["market"],
    )
    return []


_CutKey = tuple[str, bool]


def _measure_milestone_cuts(props: list[dict]) -> dict[_CutKey, MilestoneCut]:
    def line_key(prop: dict) -> tuple[str, str, float]:
        return (
            prop.get("sportsbook", DEFAULT_SHARP_SPORTSBOOK),
            build_match_context_key(prop, normalize_player_name=normalize_player_name),
            float(prop["line"]),
        )

    ou_no_vig: dict[tuple[str, str, float], float] = {}
    rungs: dict[tuple[str, str, float], tuple[float, bool]] = {}
    for prop in props:
        over_odds = prop.get("over_odds")
        if over_odds is None:
            continue
        if prop.get("line_kind") == "milestone":
            rungs[line_key(prop)] = (american_to_implied(int(over_odds)), bool(prop.get("is_live")))
        elif prop.get("under_odds") is not None:
            ou_no_vig[line_key(prop)] = multiplicative_devig(
                int(over_odds), int(prop["under_odds"])
            )[0]

    shared: dict[_CutKey, list[tuple[float, float]]] = {}
    for key, (raw, is_live) in rungs.items():
        pairs = shared.setdefault((key[0], is_live), [])
        if key in ou_no_vig:
            pairs.append((raw, ou_no_vig[key]))
    return {
        (book, is_live): measure_milestone_cut(pairs, is_live=is_live)
        for (book, is_live), pairs in shared.items()
    }


def _devig_milestone_props(
    props: list[dict],
) -> tuple[list[dict], dict[_CutKey, MilestoneCut]]:
    cuts = _measure_milestone_cuts(props)
    out: list[dict] = []
    for prop in props:
        if prop.get("line_kind") != "milestone" or prop.get("over_odds") is None:
            out.append(prop)
            continue
        cut = cuts[(prop.get("sportsbook", DEFAULT_SHARP_SPORTSBOOK), bool(prop.get("is_live")))]
        out.append(
            {
                **prop,
                "fair_over": apply_milestone_cut(
                    american_to_implied(int(prop["over_odds"])), cut
                ),
                "milestone_devig_method": cut.devig_method,
            }
        )
    return out, cuts


def _log_milestone_cuts(cuts: dict[_CutKey, MilestoneCut]) -> None:
    from config import settings

    measured_rows: list[tuple[str, int, int]] = []
    for (book, is_live), cut in sorted(cuts.items()):
        label = f"{book} {'live' if is_live else 'pregame'}"
        even_price = implied_to_american(cut.even_price_probability)
        if cut.measured:
            measured_rows.append((label, even_price, cut.shared_lines))
        else:
            logger.warning(
                f"milestone de-vig {label}: only {cut.shared_lines} lines "
                f"(need {settings.MILESTONE_CUT_MIN_SHARED_LINES}), "
                f"using default: posted {even_price:+d} = fair 50%"
            )
    if measured_rows:
        width = max(len(label) for label, _, _ in measured_rows)
        rows = [
            f"{label:<{width}}  {price:+d}  ({lines} lines)"
            for label, price, lines in measured_rows
        ]
        logger.debug("\n".join(["milestone de-vig, posted price that is a fair 50%:", *rows]))


def _index_books(
    dk_props: list[dict],
    fd_props: list[dict] | None,
    tsb_props: list[dict] | None,
) -> tuple[
    dict[str, list[dict]],
    dict[str, list[dict]],
    dict[str, list[dict]],
    dict[_CutKey, MilestoneCut],
]:
    indexes: list[dict[str, list[dict]]] = []
    cuts: dict[_CutKey, MilestoneCut] = {}
    for props in (dk_props, fd_props or [], tsb_props or []):
        devigged, book_cuts = _devig_milestone_props(props)
        indexes.append(index_by_match_context(devigged))
        cuts |= book_cuts
    dk_index, fd_index, tsb_index = indexes
    return dk_index, fd_index, tsb_index, cuts


_Ladder = dict[str, dict[float, dict]]


@dataclass(frozen=True)
class _SharpMatch:
    resolved: ResolvedSharpQuote | None
    reason: str | None
    dk_ou: _Ladder
    fd_ou: _Ladder
    tsb_ou: _Ladder
    milestone: _Ladder
    ladder_rungs: dict[str, list[dict]]


def _match_sharp_quote(
    dfs_prop: dict,
    dk_index: dict[str, list[dict]],
    fd_index: dict[str, list[dict]],
    tsb_index: dict[str, list[dict]],
) -> _SharpMatch:
    filtered_dk, filtered_fd, filtered_tsb = (
        _drop_same_named_players(_filter_sharp_props_by_match_context(dfs_prop, index))
        for index in (dk_index, fd_index, tsb_index)
    )
    if not filtered_dk and not filtered_fd and not filtered_tsb:
        return _SharpMatch(None, "no_dk_market", {}, {}, {}, {}, {})

    dk_ou = build_player_market_ladder(filtered_dk, normalize_player_name=normalize_player_name)
    fd_ou = build_player_market_ladder(filtered_fd, normalize_player_name=normalize_player_name)
    tsb_ou = build_player_market_ladder(
        filtered_tsb, normalize_player_name=normalize_player_name
    )
    milestone_ladders = build_milestone_ladders(
        [
            prop
            for prop in (*filtered_dk, *filtered_fd, *filtered_tsb)
            if prop.get("line_kind") == "milestone"
        ],
        normalize_player_name=normalize_player_name,
    )
    milestone = merge_milestone_ladders(milestone_ladders)

    if fd_index or tsb_index:
        resolved, reason = resolve_multi_book_sharp_quote(
            dfs_prop,
            dk_ou,
            fd_ou,
            normalize_player_name=normalize_player_name,
            dk_milestone_ladder=milestone_ladders.get("DraftKings"),
            fd_milestone_ladder=milestone_ladders.get("FanDuel"),
            tsb_ou_ladder=tsb_ou if tsb_index else None,
            tsb_milestone_ladder=milestone_ladders.get("theScore Bet"),
        )
    else:
        resolved, reason = resolve_book_sharp_quote(
            "DraftKings",
            dfs_prop,
            dk_ou,
            milestone,
            normalize_player_name=normalize_player_name,
        )
    pm_key = build_player_market_key(dfs_prop)
    ladder_rungs: dict[str, list[dict]] = {}
    for props, ou in ((filtered_dk, dk_ou), (filtered_fd, fd_ou), (filtered_tsb, tsb_ou)):
        if not props:
            continue
        book = props[0].get("sportsbook", DEFAULT_SHARP_SPORTSBOOK)
        rungs = nearest_ladder_rungs(
            ou.get(pm_key, {}),
            milestone_ladders.get(book, {}).get(pm_key, {}),
            float(dfs_prop["line"]),
        )
        if rungs:
            ladder_rungs[book] = rungs
    return _SharpMatch(resolved, reason, dk_ou, fd_ou, tsb_ou, milestone, ladder_rungs)


def _breakeven_probability(
    dfs_prop: dict,
    *,
    dfs_breakeven_odds: int,
    include_flat_lines: bool,
) -> float | None:
    """Implied breakeven for the DFS side; None when flat lines are skipped."""
    line = float(dfs_prop["line"])
    if is_flat_line(line) and not include_flat_lines:
        return None
    base = american_to_implied(dfs_breakeven_odds)
    if is_flat_line(line):
        return adjusted_breakeven_probability(base, dfs_prop["market"])
    return base


def _favored_no_vig(fair_over: float, fair_under: float) -> tuple[str, float]:
    """Return the de-vig favored side and its fair probability."""
    if fair_over >= fair_under:
        return "over", fair_over
    return "under", fair_under


_COIN_FLIP_TOLERANCE = 1e-9


def _pick_side(
    fair_over: float | None, fair_under: float | None
) -> tuple[str, float] | None:
    """One row per DFS prop: the higher-EV allowed side, or ``O/U`` on an exact coin flip.

    Both sides of a prop share one breakeven, so EV order equals fair-probability order.
    ``None`` marks a side the DFS book does not offer.
    """
    if fair_over is None:
        return None if fair_under is None else ("under", fair_under)
    if fair_under is None:
        return "over", fair_over
    if abs(fair_over - fair_under) < _COIN_FLIP_TOLERANCE:
        return "O/U", fair_over
    return ("over", fair_over) if fair_over > fair_under else ("under", fair_under)


def _append_side_opportunity(
    opportunities: list[dict],
    *,
    dfs_prop: dict,
    resolved: ResolvedSharpQuote,
    ladder_rungs: dict[str, list[dict]],
    side: str,
    fair_prob: float,
    breakeven_prob: float,
    fair_over: float,
    fair_under: float,
    dfs_sportsbook: str,
) -> None:
    ev = calculate_ev(fair_prob, breakeven_prob)
    no_vig_side, no_vig_prob = _favored_no_vig(fair_over, fair_under)
    ev_from_milestone = resolved.ev_line_kind == "milestone"
    undisclosed_vig_caveat = ev_from_milestone
    plus_ev = ev > 0
    dk_over, dk_under, fd_over, fd_under, tsb_over, tsb_under = (
        _book_odds_from_resolved(resolved)
    )
    sharp_by_book = (
        dict(resolved.sharp_by_book) if resolved.sharp_by_book else None
    )
    sharp_books = list(resolved.sharp_books) or [DEFAULT_SHARP_SPORTSBOOK]
    fair_over_by_book = resolved.fair_over_by_book or ((sharp_books[0], fair_over),)

    opportunities.append(
        {
            "player": dfs_prop["player"],
            "league": dfs_prop.get("league", ""),
            "market": dfs_prop["market"],
            "line": float(dfs_prop["line"]),
            "line_kind": dfs_prop.get("line_kind", line_kind(float(dfs_prop["line"]))),
            "side": side,
            "ev": round(ev, 4),
            "ev_pct": round(calculate_ev_percent(fair_prob, breakeven_prob), 2),
            "plus_ev": plus_ev,
            "side_hit_pct": round(implied_prob_to_pct(fair_prob), 2),
            "no_vig_implied_pct": implied_prob_to_pct(no_vig_prob),
            "no_vig_favored_side": no_vig_side,
            "betr_implied_pct": implied_prob_to_pct(breakeven_prob),
            "dk_over_odds": dk_over,
            "dk_under_odds": dk_under,
            "fd_over_odds": fd_over,
            "fd_under_odds": fd_under,
            "tsb_over_odds": tsb_over,
            "tsb_under_odds": tsb_under,
            "sharp_books": sharp_books,
            "betr_line": resolved.betr_line,
            "dk_matched_line": resolved.dk_line,
            "dk_main_line": resolved.dk_main_line,
            "line_source": resolved.adjustment_method,
            "corroborated": resolved.corroborated,
            "dk_line_kind": _book_field("DraftKings", "line_kind", resolved),
            "fd_line_kind": _book_field("FanDuel", "line_kind", resolved),
            "tsb_line_kind": _book_field("theScore Bet", "line_kind", resolved),
            "dk_milestone_one_sided": _book_field(
                "DraftKings", "milestone_one_sided", resolved
            ),
            "fd_milestone_one_sided": _book_field(
                "FanDuel", "milestone_one_sided", resolved
            ),
            "tsb_milestone_one_sided": _book_field(
                "theScore Bet", "milestone_one_sided", resolved
            ),
            "dk_line_source": _book_field("DraftKings", "line_source", resolved),
            "fd_line_source": _book_field("FanDuel", "line_source", resolved),
            "tsb_line_source": _book_field("theScore Bet", "line_source", resolved),
            "sharp_by_book": sharp_by_book,
            "hit_pct_by_book": {
                book: implied_prob_to_pct(1.0 - over if side == "under" else over)
                for book, over in fair_over_by_book
            },
            "ladder_rungs": ladder_rungs,
            "dk_quote_one_sided": undisclosed_vig_caveat,
            "undisclosed_vig_caveat": undisclosed_vig_caveat,
            "plus_ev_milestone_caveat": undisclosed_vig_caveat and plus_ev,
            "milestone_devig_method": resolved.milestone_devig_method,
            "not_true_devig": ev_from_milestone,
            "dfs_sportsbook": dfs_sportsbook,
            "sharp_sportsbook": DEFAULT_SHARP_SPORTSBOOK,
            "is_live": dfs_prop.get("is_live", False),
            "game": dfs_prop.get("game"),
            "team": dfs_prop.get("team"),
        }
    )


def find_ev_opportunities(
    dfs_props: list[dict],
    sportsbook_props: list[dict],
    *,
    fanduel_props: list[dict] | None = None,
    tsb_props: list[dict] | None = None,
    dfs_side: DFSSide = BETR,
    dfs_breakeven_odds: int | None = None,
    min_ev: float | None = None,
    top_n: int | None = None,
    include_flat_lines: bool = False,
) -> list[dict]:
    """
    Match DFS props to sharp sportsbook lines and return ranked plays.

    Resolves DK (+ optional FanDuel) prices onto each Betr line before de-vig
    and EV calculation. Two or more books with a fair price at the line are averaged.
    """
    opportunities: list[dict] = []
    dk_index, fd_index, tsb_index, cuts = _index_books(
        sportsbook_props, fanduel_props, tsb_props
    )
    _log_milestone_cuts(cuts)
    effective_breakeven_odds = (
        dfs_breakeven_odds
        if dfs_breakeven_odds is not None
        else dfs_side.breakeven_odds
    )

    for dfs_prop in dfs_props:
        if not dfs_prop.get("is_live") and not dfs_prop.get("event_start"):
            continue

        breakeven_prob = _breakeven_probability(
            dfs_prop,
            dfs_breakeven_odds=effective_breakeven_odds,
            include_flat_lines=include_flat_lines,
        )
        if breakeven_prob is None:
            continue

        match = _match_sharp_quote(dfs_prop, dk_index, fd_index, tsb_index)
        resolved = match.resolved
        if resolved is not None and is_ev_eligible_quote(resolved):
            fair_over, fair_under = fair_probs_from_resolved(resolved)
            picked = _pick_side(
                fair_over if dfs_prop.get("over_odds") is not None else None,
                fair_under if dfs_prop.get("under_odds") is not None else None,
            )
            if picked is not None:
                side, fair_prob = picked
                _append_side_opportunity(
                    opportunities,
                    dfs_prop=dfs_prop,
                    resolved=resolved,
                    ladder_rungs=match.ladder_rungs,
                    side=side,
                    fair_prob=fair_prob,
                    breakeven_prob=breakeven_prob,
                    fair_over=fair_over,
                    fair_under=fair_under,
                    dfs_sportsbook=dfs_side.name,
                )

    opportunities.sort(key=lambda row: row["ev"], reverse=True)
    if min_ev is not None:
        opportunities = [row for row in opportunities if row["ev"] >= min_ev]
    if top_n is not None:
        return opportunities[:top_n]
    return opportunities


def compare_betr_vs_draftkings(
    betr_props: list[dict],
    draftkings_props: list[dict],
    *,
    fanduel_props: list[dict] | None = None,
    tsb_props: list[dict] | None = None,
    dfs_side: DFSSide = BETR,
    min_ev: float | None = None,
    dfs_breakeven_odds: int | None = None,
    top_n: int | None = None,
    include_flat_lines: bool = False,
) -> list[dict]:
    """Compare normalized Betr props against sharp books and return ranked plays."""
    return find_ev_opportunities(
        betr_props,
        draftkings_props,
        fanduel_props=fanduel_props,
        tsb_props=tsb_props,
        dfs_side=dfs_side,
        dfs_breakeven_odds=dfs_breakeven_odds,
        min_ev=min_ev,
        top_n=top_n,
        include_flat_lines=include_flat_lines,
    )


def _betr_unmatched_reason(
    betr_prop: dict, match: _SharpMatch, *, include_flat_lines: bool
) -> str | None:
    if is_flat_line(float(betr_prop["line"])) and not include_flat_lines:
        return "flat_line_skipped"
    if match.resolved is None:
        return match.reason or "no_dk_market"
    if not is_ev_eligible_quote(match.resolved):
        return "no_exact_sharp_line"
    return None


_REASON_COUNT_KEYS = {
    "no_dk_market": "unmatched_betr_no_dk_market",
    "no_exact_sharp_line": "unmatched_betr_no_exact_sharp_line",
    "line_mismatch": "unmatched_betr_line_mismatch",
    **dict.fromkeys(OUTSIDE_PRICED_LINES_REASONS, "unmatched_betr_no_dk_bracket"),
    "flat_line_skipped": "unmatched_betr_flat_line_skipped",
    "dk_missing_odds": "unmatched_betr_dk_missing_odds",
}


def compute_match_stats(
    betr_props: list[dict],
    draftkings_props: list[dict],
    *,
    fanduel_props: list[dict] | None = None,
    tsb_props: list[dict] | None = None,
    include_flat_lines: bool = False,
) -> dict[str, int | float]:
    """Count cross-book matches, unmatched props, and Betr match rate."""
    dk_index, fd_index, tsb_index, _ = _index_books(
        draftkings_props, fanduel_props, tsb_props
    )
    books = {
        "betr": betr_props,
        "dk": draftkings_props,
        "fd": fanduel_props or [],
        "tsb": tsb_props or [],
    }

    matched = 0
    counts = dict.fromkeys(_REASON_COUNT_KEYS.values(), 0)

    for betr_prop in betr_props:
        match = _match_sharp_quote(betr_prop, dk_index, fd_index, tsb_index)
        reason = _betr_unmatched_reason(
            betr_prop, match, include_flat_lines=include_flat_lines
        )
        if reason is None:
            matched += 1
            continue
        count_key = _REASON_COUNT_KEYS.get(
            reason, "unmatched_betr_line_mismatch"
        )
        counts[count_key] += 1

    unmatched_betr = sum(counts.values())

    betr_total = len(betr_props)
    match_rate = round(100.0 * matched / betr_total, 1) if betr_total else 0.0

    return {
        **{f"{book}_props": len(props) for book, props in books.items()},
        **{
            f"{book}_player_markets": len({build_player_market_key(p) for p in props})
            for book, props in books.items()
        },
        "matched_keys": matched,
        "unmatched_betr": unmatched_betr,
        "unmatched_betr_no_dk_line": counts["unmatched_betr_no_dk_market"]
        + counts["unmatched_betr_no_exact_sharp_line"]
        + counts["unmatched_betr_line_mismatch"]
        + counts["unmatched_betr_no_dk_bracket"],
        "unmatched_betr_no_dk_market": counts["unmatched_betr_no_dk_market"],
        "unmatched_betr_no_exact_sharp_line": counts[
            "unmatched_betr_no_exact_sharp_line"
        ],
        "unmatched_betr_line_mismatch": counts["unmatched_betr_line_mismatch"],
        "unmatched_betr_no_dk_bracket": counts["unmatched_betr_no_dk_bracket"],
        "unmatched_betr_flat_line_skipped": counts["unmatched_betr_flat_line_skipped"],
        "unmatched_betr_dk_missing_odds": counts["unmatched_betr_dk_missing_odds"],
        "betr_match_rate_pct": match_rate,
    }


def list_unmatched_betr_props(
    betr_props: list[dict],
    draftkings_props: list[dict],
    *,
    fanduel_props: list[dict] | None = None,
    tsb_props: list[dict] | None = None,
    include_flat_lines: bool = False,
) -> list[dict]:
    """Betr props that cannot be compared to sharp books, with reason and available lines."""
    dk_index, fd_index, tsb_index, _ = _index_books(
        draftkings_props, fanduel_props, tsb_props
    )
    unmatched: list[dict] = []

    for betr_prop in betr_props:
        match = _match_sharp_quote(betr_prop, dk_index, fd_index, tsb_index)
        reason = _betr_unmatched_reason(
            betr_prop, match, include_flat_lines=include_flat_lines
        )
        if reason is None:
            continue
        pm_key = build_player_market_key(betr_prop)
        dk_lines = sorted(
            set(match.dk_ou.get(pm_key, {})) | set(match.milestone.get(pm_key, {}))
        )
        fd_lines = sorted(match.fd_ou.get(pm_key, {}))
        tsb_lines = sorted(match.tsb_ou.get(pm_key, {}))
        unmatched.append(
            {
                "player": betr_prop["player"],
                "market": betr_prop["market"],
                "line": float(betr_prop["line"]),
                "line_kind": betr_prop.get(
                    "line_kind", line_kind(float(betr_prop["line"]))
                ),
                "match_key": build_prop_key(betr_prop),
                "reason": reason,
                "dk_lines_available": dk_lines,
                "fd_lines_available": fd_lines,
                "tsb_lines_available": tsb_lines,
            }
        )

    return unmatched
