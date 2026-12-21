import json
import math
from pathlib import Path

import pytest
from loguru import logger

from config.settings import (
    MILESTONE_CUT_DEFAULT_LIVE,
    MILESTONE_CUT_MIN_SHARED_LINES,
    MILESTONE_CUT_SLOPE_LIVE,
)
from core.engine import (
    _devig_milestone_props,
    _index_books,
    find_ev_opportunities,
    normalize_player_name,
)
from core.ev_display import (
    _MILESTONE_GLYPH,
    _format_src,
    format_ev_opportunity_row,
    format_ou_odds,
)
from core.ladder_index import (
    build_milestone_ladder,
    build_milestone_ladders,
    build_player_market_ladder,
    merge_milestone_ladders,
)
from core.line_adjustment import (
    is_ev_eligible_quote,
    resolve_sharp_quote,
)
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


def test_is_ev_eligible_milestone_exact_admitted():
    from core.line_adjustment import ResolvedSharpQuote

    admitted = ResolvedSharpQuote(
        over_odds=-200,
        under_odds=None,
        dk_line=0.5,
        betr_line=0.5,
        adjustment_method="milestone_exact",
        corroborated=False,
        dk_main_line=0.5,
        ev_line_kind="milestone",
        milestone_admitted=True,
        milestone_devig_method="affine_default",
    )
    assert is_ev_eligible_quote(admitted)

    rejected = ResolvedSharpQuote(
        over_odds=110,
        under_odds=None,
        dk_line=0.5,
        betr_line=0.5,
        adjustment_method="milestone_exact",
        corroborated=False,
        dk_main_line=0.5,
        ev_line_kind="milestone",
        milestone_admitted=False,
    )
    assert not is_ev_eligible_quote(rejected)

    interpolated = ResolvedSharpQuote(
        over_odds=-200,
        under_odds=None,
        dk_line=1.0,
        betr_line=1.0,
        adjustment_method="milestone_interpolated",
        corroborated=False,
        dk_main_line=0.5,
        ev_line_kind="milestone",
        milestone_admitted=True,
    )
    assert not is_ev_eligible_quote(interpolated)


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
    assert row["milestone_admitted"] is True
    assert row["milestone_devig_method"] == "affine_default"
    assert row["not_true_devig"] is True
    assert row["undisclosed_vig_caveat"] is True
    assert row["sharp_books"] == ["DraftKings"]


def test_find_ev_opportunities_skips_non_admitted_milestone():
    betr = [
        {
            "sportsbook": "Betr",
            "player": "Alex Caruso",
            "market": "steals",
            "line": 1.5,
            "over_odds": -120,
            "under_odds": -120,
        }
    ]
    dk = [
        {
            "sportsbook": "DraftKings",
            "player": "Alex Caruso",
            "market": "steals",
            "line": 1.5,
            "line_kind": "milestone",
            "milestone_threshold": 2,
            "over_odds": 110,
        }
    ]
    assert find_ev_opportunities(betr, dk) == []


def test_non_dk_milestone_sets_sharp_books():
    ou_ladder = build_player_market_ladder([], normalize_player_name=normalize_player_name)
    milestone_ladder = build_milestone_ladder(
        _devig_milestone_props([
            {
                "player": "Test Player",
                "market": "hits",
                "line": 0.5,
                "line_kind": "milestone",
                "milestone_threshold": 1,
                "over_odds": -220,
                "sportsbook": "FutureBook",
            }
        ])[0],
        normalize_player_name=normalize_player_name,
    )
    betr = {
        "player": "Test Player",
        "market": "hits",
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
    assert quote.sharp_books == ("FutureBook",)
    assert quote.milestone_admitted is True


def test_cli_renders_milestone_src_badge():
    row = {
        "player": "Francisco Lindor",
        "league": "MLB",
        "side": "over",
        "market": "hits",
        "line": 0.5,
        "side_hit_pct": 68.0,
        "ev_pct": 4.5,
        "dk_over_odds": -200,
        "dk_under_odds": None,
        "line_source": "milestone_exact",
    }
    line = format_ev_opportunity_row(row)
    assert _format_src({"line_source": "milestone_exact"}) in line


def test_fd_milestone_admitted_on_ev_board():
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
    results = find_ev_opportunities(betr, [], fanduel_props=fd_props)
    over_rows = [row for row in results if row["side"] == "over"]
    assert over_rows
    row = over_rows[0]
    assert row["milestone_admitted"] is True
    assert row["not_true_devig"] is True
    assert row["sharp_books"] == ["FanDuel"]
    assert row["fd_over_odds"] is not None
    assert row["dk_over_odds"] is None
    assert _format_src({"line_source": "milestone_exact"}) in format_ev_opportunity_row(row)


def test_fd_ou_preferred_over_fd_milestone():
    ou_ladder = build_player_market_ladder(
        [
            {
                "player": "Vladimir Guerrero Jr.",
                "market": "hits",
                "line": 0.5,
                "over_odds": -120,
                "under_odds": -110,
                "is_main_line": True,
                "sportsbook": "FanDuel",
            }
        ],
        normalize_player_name=normalize_player_name,
    )
    milestone_ladder = build_milestone_ladder(
        _devig_milestone_props([
            {
                "player": "Vladimir Guerrero Jr.",
                "market": "hits",
                "line": 0.5,
                "line_kind": "milestone",
                "milestone_threshold": 1,
                "over_odds": -270,
                "sportsbook": "FanDuel",
            }
        ])[0],
        normalize_player_name=normalize_player_name,
    )
    betr = {
        "player": "Vladimir Guerrero Jr.",
        "market": "hits",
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
    assert quote.adjustment_method == "exact"
    assert quote.ev_line_kind == "ou"


def test_admitted_milestone_surfaces_when_dk_ou_takes_precedence():
    """DK O/U + FD milestone at same line → one combo row, EV from DK O/U."""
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
    assert row["line_source"] == "exact"
    assert row["dk_over_odds"] == -130
    assert row["dk_under_odds"] == -110
    assert row["fd_over_odds"] == -220
    assert row["fd_under_odds"] is None
    assert row["fd_milestone_one_sided"] is True
    assert row["not_true_devig"] is False
    assert row["sharp_books"] == ["DraftKings", "FanDuel"]
    line = format_ev_opportunity_row(row)
    assert format_ou_odds(-220, None, milestone_one_sided=True) in line
    assert "exact" in line
    assert _MILESTONE_GLYPH in line
    assert "🔶" not in line


def test_dk_milestone_wins_when_fd_collides_at_same_line():
    """DK milestone must not be replaced by FD at the same threshold."""
    ou_ladder = build_player_market_ladder([], normalize_player_name=normalize_player_name)
    props = [
        {
            "player": "Junior Perez",
            "market": "h+r+rbi",
            "line": 0.5,
            "line_kind": "milestone",
            "milestone_threshold": 1,
            "over_odds": -114,
            "sportsbook": "DraftKings",
        },
        {
            "player": "Junior Perez",
            "market": "h+r+rbi",
            "line": 0.5,
            "line_kind": "milestone",
            "milestone_threshold": 1,
            "over_odds": -165,
            "sportsbook": "FanDuel",
        },
    ]
    milestone_ladder = merge_milestone_ladders(
        build_milestone_ladders(_devig_milestone_props(props)[0], normalize_player_name=normalize_player_name)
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
    assert quote.sharp_books == ("DraftKings",)
    assert quote.book_quote("DraftKings").over_odds == -114
    assert quote.book_quote("FanDuel") is None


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
    sink_id = logger.add(lambda message: records.append(message.record), level="INFO")
    try:
        find_ev_opportunities([], trimmed)
        rows = _milestone_rows_after_indexing(trimmed)
    finally:
        logger.remove(sink_id)

    cut_lines = [r["message"] for r in records if r["message"].startswith("milestone cut")]
    assert len(cut_lines) == 1, cut_lines
    assert cut_lines[0].startswith("milestone cut DraftKings live: ")
    assert f"{shared_lines} shared lines" in cut_lines[0]
    assert ("default" in cut_lines[0]) is not measured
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
