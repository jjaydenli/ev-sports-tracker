import json
import math
from pathlib import Path

import pytest
from loguru import logger

from config.settings import (
    LINE_AXIS_EXPONENT,
    MILESTONE_CUT_DEFAULT_LIVE,
    MILESTONE_CUT_DEFAULT_PREGAME,
    MILESTONE_CUT_MIN_SHARED_LINES,
    MILESTONE_CUT_SLOPE_LIVE,
    MILESTONE_CUT_SLOPE_PREGAME,
)
from core.engine import (
    _devig_milestone_props,
    _index_books,
    find_ev_opportunities,
    normalize_player_name,
)
from core.ladder_index import (
    build_milestone_ladder,
    build_milestone_ladders,
    build_player_market_ladder,
    merge_milestone_ladders,
    nearest_ladder_rungs,
)
from core.line_adjustment import (
    is_ev_eligible_quote,
    resolve_sharp_quote,
)
from core.resolution_math import interpolate_fair_over
from parsers.fd_parser import parse_fd_props
from scrapers.sportsbooks.dk_api import (
    flatten_markets_response,
    flatten_milestone_markets_response,
)
from scrapers.sportsbooks.fd_api import flatten_event_page_response
from utils.math_utils import (
    american_to_implied,
    multiplicative_devig,
)

_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "dk_milestone_ladder.json"
_FD_MILESTONE_FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "fd_event_35733870_milestones.json"
)


@pytest.fixture
def milestone_fixture() -> dict:
    return json.loads(_FIXTURE.read_text())


def _lindor_milestone_ladder(fixture: dict) -> dict:
    props = [
        {
            "player": fixture["player"],
            "market": fixture["market"],
            "line": row["line"],
            "line_kind": "milestone",
            "milestone_threshold": row["milestone_threshold"],
            "over_odds": row["over_odds"],
            "is_main_line": row["is_main_line"],
            "sportsbook": "DraftKings",
        }
        for row in fixture["milestone_ladder"]
    ]
    return build_milestone_ladder(_devig_milestone_props(props)[0], normalize_player_name=normalize_player_name)


def test_is_ev_eligible_milestone_exact():
    from core.line_adjustment import ResolvedSharpQuote

    exact = ResolvedSharpQuote(
        over_odds=-200,
        under_odds=None,
        dk_line=0.5,
        betr_line=0.5,
        adjustment_method="milestone_exact",
        corroborated=False,
        dk_main_line=0.5,
        ev_line_kind="milestone",
        milestone_devig_method="affine_default",
    )
    assert is_ev_eligible_quote(exact)


def test_ou_preferred_over_milestone_precedence(milestone_fixture):
    ou_ladder = build_player_market_ladder(
        [
            {
                "player": milestone_fixture["player"],
                "market": milestone_fixture["market"],
                "line": 1.5,
                "over_odds": -120,
                "under_odds": -110,
                "is_main_line": True,
            }
        ],
        normalize_player_name=normalize_player_name,
    )
    milestone_ladder = _lindor_milestone_ladder(milestone_fixture)
    betr = {
        "player": milestone_fixture["player"],
        "market": milestone_fixture["market"],
        "line": 1.5,
        "over_odds": -120,
        "under_odds": -120,
    }
    quote, _ = resolve_sharp_quote(
        betr,
        ou_ladder,
        normalize_player_name=normalize_player_name,
        milestone_ladder=milestone_ladder,
    )
    assert quote is not None
    assert quote.adjustment_method == "exact"
    assert quote.ev_line_kind == "ou"


def test_find_ev_opportunities_admits_sharp_milestone(milestone_fixture):
    event_start = "2026-06-19T23:00:00.000Z"
    betr = [
        {
            "sportsbook": "Betr",
            "player": milestone_fixture["player"],
            "market": milestone_fixture["market"],
            "line": 0.5,
            "over_odds": -120,
            "under_odds": -120,
            "event_start": event_start,
        }
    ]
    dk = [
        {
            "sportsbook": "DraftKings",
            "player": milestone_fixture["player"],
            "market": milestone_fixture["market"],
            "line": row["line"],
            "line_kind": "milestone",
            "milestone_threshold": row["milestone_threshold"],
            "over_odds": row["over_odds"],
            "is_main_line": row["is_main_line"],
            "event_start": event_start,
        }
        for row in milestone_fixture["milestone_ladder"]
    ]
    results = find_ev_opportunities(betr, dk)
    over_rows = [row for row in results if row["side"] == "over"]
    assert over_rows
    row = over_rows[0]
    assert row["milestone_devig_method"] == "affine_default"
    assert row["not_true_devig"] is True
    assert row["undisclosed_vig_caveat"] is True
    assert row["sharp_books"] == ["DraftKings"]



def test_fd_milestone_on_ev_board():
    payload = json.loads(_FD_MILESTONE_FIXTURE.read_text(encoding="utf-8"))
    grouped = flatten_event_page_response(
        payload,
        event_id="35733870",
        tab="batter-props",
        markets={"total_bases"},
        league="mlb",
    )
    fd_props = parse_fd_props(grouped)
    event_start = "2026-06-19T23:00:00.000Z"
    for prop in fd_props:
        prop["league"] = "MLB"
        prop["event_start"] = event_start
        if prop["line"] == 1.5 and prop["milestone_threshold"] == 2:
            prop["over_odds"] = -350

    betr = [
        {
            "sportsbook": "Betr",
            "player": "Vladimir Guerrero Jr.",
            "market": "total_bases",
            "line": 1.5,
            "over_odds": -120,
            "under_odds": -120,
            "league": "MLB",
            "event_start": event_start,
        }
    ]
    records: list = []
    sink_id = logger.add(lambda message: records.append(message.record), level="DEBUG")
    try:
        results = find_ev_opportunities(betr, [], fanduel_props=fd_props)
    finally:
        logger.remove(sink_id)
    over_rows = [row for row in results if row["side"] == "over"]
    assert over_rows
    row = over_rows[0]
    assert row["not_true_devig"] is True
    assert row["sharp_books"] == ["FanDuel"]
    assert row["fd_over_odds"] == -350
    assert row["dk_over_odds"] is None
    assert row["side_hit_pct"] == pytest.approx(
        100 * _hand_fair_over(-350, MILESTONE_CUT_DEFAULT_PREGAME, MILESTONE_CUT_SLOPE_PREGAME),
        abs=0.005,
    )
    cut_lines = [r["message"] for r in records if r["message"].startswith("milestone de-vig")]
    assert cut_lines and all("FanDuel pregame" in line for line in cut_lines), cut_lines



def test_ou_line_and_another_books_rung_average_and_keep_the_milestone_caveats():
    event_start = "2026-06-19T23:00:00.000Z"
    betr = [
        {
            "sportsbook": "Betr",
            "player": "Junior Perez",
            "market": "h+r+rbi",
            "line": 0.5,
            "league": "MLB",
            "over_odds": -120,
            "under_odds": -120,
            "event_start": event_start,
        }
    ]
    dk = [
        {
            "sportsbook": "DraftKings",
            "player": "Junior Perez",
            "market": "h+r+rbi",
            "line": 0.5,
            "over_odds": -130,
            "under_odds": -110,
            "is_main_line": True,
            "league": "MLB",
            "event_start": event_start,
        }
    ]
    fd = [
        {
            "sportsbook": "FanDuel",
            "player": "Junior Perez",
            "market": "h+r+rbi",
            "line": 0.5,
            "line_kind": "milestone",
            "milestone_threshold": 1,
            "over_odds": -220,
            "league": "MLB",
            "event_start": event_start,
        }
    ]
    results = find_ev_opportunities(betr, dk, fanduel_props=fd)
    over_rows = [row for row in results if row["side"] == "over"]
    assert len(over_rows) == 1
    row = over_rows[0]
    dk_no_vig = (130 / 230) / (130 / 230 + 110 / 210)
    fd_fair = _hand_fair_over(-220, MILESTONE_CUT_DEFAULT_PREGAME, MILESTONE_CUT_SLOPE_PREGAME)
    assert row["side_hit_pct"] == pytest.approx(100 * (dk_no_vig + fd_fair) / 2, abs=0.005)
    assert row["sharp_by_book"] == {"DraftKings": "exact", "FanDuel": "milestone_exact"}
    assert (row["dk_over_odds"], row["dk_under_odds"]) == (-130, -110)
    assert (row["fd_over_odds"], row["fd_under_odds"]) == (-220, None)
    assert row["fd_milestone_one_sided"] is True
    assert row["plus_ev"] is True
    caveats = (
        "not_true_devig",
        "undisclosed_vig_caveat",
        "plus_ev_milestone_caveat",
        "dk_quote_one_sided",
    )
    assert {field: row[field] for field in caveats} == dict.fromkeys(caveats, True)
    assert row["milestone_devig_method"] == "affine_default"


def test_fanduel_rung_counts_once_when_draftkings_has_no_rungs():
    event_start = "2026-06-19T23:00:00.000Z"

    def prop(book: str, over: int, **extra) -> dict:
        return {
            "sportsbook": book,
            "player": "Junior Perez",
            "market": "h+r+rbi",
            "line": 0.5,
            "over_odds": over,
            "league": "MLB",
            "event_start": event_start,
            **extra,
        }

    rung = {"line_kind": "milestone", "milestone_threshold": 1}
    [row] = find_ev_opportunities(
        [prop("Betr", -120)],
        [],
        fanduel_props=[prop("FanDuel", -300, **rung)],
        espn_props=[prop("ESPN", -150, **rung)],
    )

    fd_fair, espn_fair = (
        _hand_fair_over(odds, MILESTONE_CUT_DEFAULT_PREGAME, MILESTONE_CUT_SLOPE_PREGAME)
        for odds in (-300, -150)
    )
    assert row["side_hit_pct"] == pytest.approx(100 * (fd_fair + espn_fair) / 2, abs=0.005)
    assert row["sharp_books"] == ["FanDuel", "ESPN"]


def test_junior_perez_dk_milestone_used_when_ou_only_at_15():
    """Betr 0.5 gap-fill resolves DK 1+ milestone (-114), not FD (-165)."""
    ou_ladder = build_player_market_ladder(
        [
            {
                "sportsbook": "DraftKings",
                "player": "Junior Perez",
                "market": "h+r+rbi",
                "line": 1.5,
                "over_odds": -114,
                "under_odds": -117,
                "is_main_line": True,
            }
        ],
        normalize_player_name=normalize_player_name,
    )
    milestone_ladder = merge_milestone_ladders(
        build_milestone_ladders(
            _devig_milestone_props([
                {
                    "sportsbook": "DraftKings",
                    "player": "Junior Perez",
                    "market": "h+r+rbi",
                    "line": 0.5,
                    "line_kind": "milestone",
                    "milestone_threshold": 1,
                    "over_odds": -114,
                },
                {
                    "sportsbook": "FanDuel",
                    "player": "Junior Perez",
                    "market": "h+r+rbi",
                    "line": 0.5,
                    "line_kind": "milestone",
                    "milestone_threshold": 1,
                    "over_odds": -165,
                },
            ])[0],
            normalize_player_name=normalize_player_name,
        )
    )
    betr = {
        "player": "Junior Perez",
        "market": "h+r+rbi",
        "line": 0.5,
        "over_odds": -120,
        "under_odds": -120,
    }
    quote, _ = resolve_sharp_quote(
        betr,
        ou_ladder,
        normalize_player_name=normalize_player_name,
        milestone_ladder=milestone_ladder,
    )
    assert quote is not None
    assert quote.adjustment_method == "milestone_exact"
    assert quote.sharp_books == ("DraftKings",)
    assert quote.book_quote("DraftKings").over_odds == -114
    assert quote.book_quote("FanDuel") is None


_DK_LIVE_EVENT = Path(__file__).resolve().parents[1] / "fixtures" / "dk_nba_live_35145311"


def _dk_live_ou_and_milestone_props() -> list[dict]:
    props: list[dict] = []
    for milestone_path in sorted(_DK_LIVE_EVENT.glob("*_milestone.json")):
        market = milestone_path.stem.removesuffix("_milestone")
        ou_payload = json.loads((_DK_LIVE_EVENT / f"{market}.json").read_text())
        props += flatten_markets_response(
            ou_payload, event_id="35145311", market=market, prop_subcategory_id=""
        )
        props += flatten_milestone_markets_response(
            json.loads(milestone_path.read_text()),
            event_id="35145311",
            market=market,
            prop_subcategory_id="",
        )
    return [{**prop, "is_live": True} for prop in props]


def _rung_key(prop: dict) -> tuple[str, str, float]:
    return prop["player"], prop["market"], float(prop["line"])


def _ou_no_vig_by_line(props: list[dict]) -> dict[tuple[str, str, float], float]:
    return {
        _rung_key(prop): multiplicative_devig(prop["over_odds"], prop["under_odds"])[0]
        for prop in props
        if prop["line_kind"] != "milestone" and prop.get("under_odds") is not None
    }


def _logit(probability: float) -> float:
    return math.log(probability / (1.0 - probability))


def _hand_fair_over(over_odds: int, a: float, b: float) -> float:
    return 1.0 / (1.0 + math.exp(-(_logit(american_to_implied(over_odds)) - a) / b))


def _hand_mean_shared_line_offset(props: list[dict], b: float) -> tuple[float, int]:
    ou_no_vig = _ou_no_vig_by_line(props)
    shared = [
        _logit(american_to_implied(prop["over_odds"])) - b * _logit(ou_no_vig[_rung_key(prop)])
        for prop in props
        if prop["line_kind"] == "milestone" and _rung_key(prop) in ou_no_vig
    ]
    return sum(shared) / len(shared), len(shared)


def _milestone_rows_after_indexing(props: list[dict]) -> list[dict]:
    dk_index = _index_books(props, None, None)[0]
    return [
        row for rows in dk_index.values() for row in rows if row["line_kind"] == "milestone"
    ]


def test_milestone_fair_over_is_the_affine_cut_measured_on_shared_lines():
    props = _dk_live_ou_and_milestone_props()
    ou_no_vig = _ou_no_vig_by_line(props)
    b = MILESTONE_CUT_SLOPE_LIVE
    a, shared_lines = _hand_mean_shared_line_offset(props, b)
    assert shared_lines >= MILESTONE_CUT_MIN_SHARED_LINES

    rows = _milestone_rows_after_indexing(props)
    assert rows
    for row in rows:
        assert row["fair_over"] == pytest.approx(
            _hand_fair_over(row["over_odds"], a, b), abs=1e-9
        ), _rung_key(row)
        assert row["milestone_devig_method"] == "affine_measured"

    nesmith = next(row for row in rows if _rung_key(row) == ("Aaron Nesmith", "points", 15.5))
    assert nesmith["fair_over"] == pytest.approx(
        ou_no_vig[("Aaron Nesmith", "points", 15.5)], abs=0.01
    )


def test_board_hit_pct_on_a_rung_with_no_ou_line_uses_the_cut():
    props = _dk_live_ou_and_milestone_props()
    b = MILESTONE_CUT_SLOPE_LIVE
    a, _ = _hand_mean_shared_line_offset(props, b)
    rung = next(
        prop
        for prop in props
        if prop["line_kind"] == "milestone"
        and _rung_key(prop) == ("Pelle Larsson", "points", 14.5)
    )
    betr = {
        "sportsbook": "Betr",
        "player": "Pelle Larsson",
        "market": "points",
        "line": 14.5,
        "over_odds": -120,
        "under_odds": None,
        "is_live": True,
    }
    rows = find_ev_opportunities([betr], props)
    assert len(rows) == 1
    assert rows[0]["side"] == "over"
    assert rows[0]["side_hit_pct"] == pytest.approx(
        100 * _hand_fair_over(rung["over_odds"], a, b), abs=0.005
    )


@pytest.mark.parametrize(
    ("shared_lines", "measured"),
    [
        (MILESTONE_CUT_MIN_SHARED_LINES - 1, False),
        (MILESTONE_CUT_MIN_SHARED_LINES, True),
    ],
)
def test_milestone_cut_uses_configured_default_below_min_shared_lines(shared_lines, measured):
    props = _dk_live_ou_and_milestone_props()
    rung_keys = {_rung_key(p) for p in props if p["line_kind"] == "milestone"}
    shared_keys = sorted(rung_keys & set(_ou_no_vig_by_line(props)))
    kept = set(shared_keys[:shared_lines])
    trimmed = [
        prop
        for prop in props
        if prop["line_kind"] == "milestone"
        or _rung_key(prop) not in rung_keys
        or _rung_key(prop) in kept
    ]

    records: list = []
    sink_id = logger.add(lambda message: records.append(message.record), level="DEBUG")
    try:
        find_ev_opportunities([], trimmed)
        rows = _milestone_rows_after_indexing(trimmed)
    finally:
        logger.remove(sink_id)

    cut_records = [r for r in records if r["message"].startswith("milestone de-vig")]
    assert len(cut_records) == 1, cut_records
    cut_line = cut_records[0]["message"]
    assert f"{shared_lines} lines" in cut_line
    assert "DraftKings live" in cut_line
    if measured:
        assert cut_records[0]["level"].name == "DEBUG"
        assert cut_line.startswith("milestone de-vig, posted price that is a fair 50%:\n")
    else:
        assert cut_records[0]["level"].name == "WARNING"
        assert cut_line.startswith("milestone de-vig DraftKings live: only ")
        assert "posted -121 = fair 50%" in cut_line
    expected_method = "affine_measured" if measured else "affine_default"
    assert {row["milestone_devig_method"] for row in rows} == {expected_method}
    if not measured:
        sample = rows[0]
        assert sample["fair_over"] == pytest.approx(
            _hand_fair_over(
                sample["over_odds"], MILESTONE_CUT_DEFAULT_LIVE, MILESTONE_CUT_SLOPE_LIVE
            ),
            abs=1e-9,
        )


def _live_betr(player: str, market: str, line: float) -> dict:
    return {
        "sportsbook": "Betr",
        "player": player,
        "market": market,
        "line": line,
        "over_odds": -120,
        "under_odds": None,
        "is_live": True,
    }


def test_gap_between_rungs_prices_from_the_rungs_not_the_ou_line_on_one():
    props = _dk_live_ou_and_milestone_props()
    assert ("Bobby Portis", "pts+reb", 23.5) in _ou_no_vig_by_line(props)

    [row] = find_ev_opportunities([_live_betr("Bobby Portis", "pts+reb", 21.5)], props)

    hand_worked_on_rungs = 64.32
    assert row["side_hit_pct"] == pytest.approx(hand_worked_on_rungs, abs=0.005)
    assert row["line_source"] == "milestone_interpolated"
    assert row["sharp_books"] == ["DraftKings"]
    assert row["dk_line_source"] == "milestone_interpolated"
    assert (row["dk_over_odds"], row["dk_under_odds"]) == (None, None)
    assert row["milestone_devig_method"] == "affine_measured"
    assert row["not_true_devig"] is True


@pytest.mark.parametrize(
    ("betr_line", "milestone_over_at_23_5", "expected"),
    [
        (21.5, -120, [(19.5, -450, None, False), (23.5, -110, -120, True)]),
        (21.5, 100, [(19.5, -450, None, False), (23.5, 100, -120, True)]),
        (23.5, -120, [(19.5, -450, None, False), (24.5, 115, None, True)]),
        (29.5, -120, [(24.5, 115, None, True)]),
    ],
    ids=["ou_over_pays_more", "milestone_over_pays_more", "own_line_left_out", "top_of_ladder"],
)
def test_ladder_rungs_are_the_real_prices_either_side(
    betr_line, milestone_over_at_23_5, expected
):
    props = [
        {**prop, "over_odds": milestone_over_at_23_5}
        if prop["line_kind"] == "milestone" and _rung_key(prop) == ("Bobby Portis", "pts+reb", 23.5)
        else prop
        for prop in _dk_live_ou_and_milestone_props()
    ]
    [row] = find_ev_opportunities([_live_betr("Bobby Portis", "pts+reb", betr_line)], props)
    assert row["ladder_rungs"] == {
        "DraftKings": [
            {"line": line, "over_odds": over, "under_odds": under, "nearest": nearest}
            for line, over, under, nearest in expected
        ]
    }


@pytest.mark.parametrize(
    ("betr_line", "ou_lines", "milestone_lines", "nearest"),
    [
        (21.5, {}, {19.5: -300, 24.5: 140}, 19.5),
        (18.5, {17.5: (-128, -103)}, {19.5: 122}, 17.5),
        (10.5, {}, {9.5: -350, 11.5: 110}, 11.5),
        (8.5, {}, {7.5: -130, 9.5: 200}, 7.5),
    ],
    ids=[
        "nearer_beats_closer_to_even",
        "both_prices_beat_closer_to_even",
        "closest_to_even_is_the_higher_line",
        "closest_to_even_is_the_lower_line",
    ],
)
def test_nearest_rung_is_by_distance_then_both_prices_then_closest_to_even(
    betr_line, ou_lines, milestone_lines, nearest
):
    rungs = nearest_ladder_rungs(
        {line: {"over_odds": over, "under_odds": under} for line, (over, under) in ou_lines.items()},
        {line: {"over_odds": over} for line, over in milestone_lines.items()},
        betr_line,
    )
    assert [rung["line"] for rung in rungs if rung["nearest"]] == [nearest]


def test_threes_gap_prices_on_the_threes_axis():
    hidden = ("Klay Thompson", "threes", 2.5)
    props = [
        prop
        for prop in _dk_live_ou_and_milestone_props()
        if prop["line_kind"] != "milestone" or _rung_key(prop) != hidden
    ]
    [row] = find_ev_opportunities([_live_betr(*hidden)], props)
    hand_worked_on_square_root_axis = 27.61
    assert row["side_hit_pct"] == pytest.approx(hand_worked_on_square_root_axis, abs=0.005)


_POINTS_FAMILY = ("points", "pra", "pts+reb", "pts+ast")


def _dk_pregame_milestone_props() -> list[dict]:
    fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    props: list[dict] = []
    for market in _POINTS_FAMILY:
        path = fixtures / f"dk_markets_nba_pregame_{market}_milestone_35151198.json"
        props += flatten_milestone_markets_response(
            json.loads(path.read_text()),
            event_id="35151198",
            market=market,
            prop_subcategory_id="",
        )
    return props


@pytest.mark.parametrize(
    ("load_props", "max_mean_abs_pp"),
    [(_dk_live_ou_and_milestone_props, 1.5), (_dk_pregame_milestone_props, 0.5)],
    ids=["live", "pregame"],
)
def test_hidden_rung_is_recovered_from_its_neighbours(load_props, max_mean_abs_pp):
    ladders: dict[tuple[str, str], dict[float, float]] = {}
    for prop in _devig_milestone_props(load_props())[0]:
        if prop["line_kind"] == "milestone" and prop["market"] in _POINTS_FAMILY:
            ladders.setdefault((prop["player"], prop["market"]), {})[prop["line"]] = prop[
                "fair_over"
            ]

    errors_pp: list[float] = []
    for ladder in ladders.values():
        lines = sorted(ladder)
        for below, line, above in zip(lines, lines[1:], lines[2:], strict=False):
            betr_like = min(line - below, above - line) == 1 and above - below <= 5
            if not betr_like or not 0.35 <= ladder[line] <= 0.70:
                continue
            rest = {other: fair for other, fair in ladder.items() if other != line}
            predicted = interpolate_fair_over(rest, line, axis_exponent=LINE_AXIS_EXPONENT)
            errors_pp.append(100 * (predicted - ladder[line]))

    assert len(errors_pp) >= 30
    assert sum(map(abs, errors_pp)) / len(errors_pp) <= max_mean_abs_pp
    assert abs(sum(errors_pp) / len(errors_pp)) <= 0.3
