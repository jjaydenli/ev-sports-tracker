import json
from pathlib import Path

import pytest

from config.dk_subcategories import subcategories_for_league
from core.engine import (
    compute_match_stats,
    list_unmatched_betr_props,
)
from core.ev_pipeline import persist_match_diagnostics
from parsers.normalize import normalize_platform
from scrapers.sportsbooks.dk.dk_api import flatten_milestone_markets_response
from scrapers.sportsbooks.fd.fd_api import flatten_event_page_response

_FIXTURES = Path("tests/fixtures")


def test_compute_match_stats_counts_cross_book_matches():
    betr = [
        {
            "player": "Test Player",
            "market": "points",
            "line": 20.5,
            "over_odds": -120,
            "under_odds": -120,
        },
        {
            "player": "No Match",
            "market": "assists",
            "line": 5.5,
            "over_odds": -120,
            "under_odds": -120,
        },
    ]
    dk = [
        {
            "player": "Test Player",
            "market": "points",
            "line": 20.5,
            "over_odds": -110,
            "under_odds": -110,
        },
        {
            "player": "DK Only",
            "market": "rebounds",
            "line": 8.5,
            "over_odds": -110,
            "under_odds": -110,
        },
    ]

    stats = compute_match_stats(betr, dk)

    assert stats["betr_props"] == 2
    assert stats["dk_props"] == 2
    assert stats["matched_keys"] == 1
    assert stats["unmatched_betr"] == 1
    assert stats["unmatched_betr_no_dk_market"] == 1
    assert stats["unmatched_betr_dk_missing_odds"] == 0
    assert stats["betr_match_rate_pct"] == 50.0


def test_list_unmatched_betr_includes_reason_and_key():
    betr = [
        {
            "player": "No Match",
            "market": "assists",
            "line": 5.5,
            "over_odds": -120,
            "under_odds": -120,
        },
    ]
    dk: list[dict] = []

    unmatched = list_unmatched_betr_props(betr, dk)

    assert len(unmatched) == 1
    assert unmatched[0]["player"] == "No Match"
    assert unmatched[0]["reason"] == "no_dk_market"
    assert unmatched[0]["dk_lines_available"] == []
    assert unmatched[0]["match_key"] == "no match|assists|5.5"


def test_compute_match_stats_no_bracket_counts_as_no_dk_bracket():
    """A single-sided anchor (no bracketing pair) can't interpolate — counts as unbracketed, not matched."""
    betr = [
        {
            "player": "Shai Gilgeous-Alexander",
            "market": "points",
            "line": 28.5,
            "over_odds": -120,
            "under_odds": -120,
        },
    ]
    dk = [
        {
            "player": "Shai Gilgeous-Alexander",
            "market": "points",
            "line": 29.5,
            "over_odds": -145,
            "under_odds": 110,
            "is_main_line": True,
        },
    ]

    stats = compute_match_stats(betr, dk)

    assert stats["matched_keys"] == 0
    assert stats["unmatched_betr"] == 1
    assert stats["unmatched_betr_no_dk_bracket"] == 1
    assert stats["unmatched_betr_no_exact_sharp_line"] == 0


def test_line_past_the_end_rung_is_refused_and_counted():
    fixture = _FIXTURES / "dk_nba_live_35145311" / "points_milestone.json"
    dk = [
        {**row, "is_live": True}
        for row in flatten_milestone_markets_response(
            json.loads(fixture.read_text(encoding="utf-8")),
            event_id="35145311",
            market="points",
            prop_subcategory_id="",
        )
    ]
    betr = [
        {
            "player": "Klay Thompson",
            "market": "points",
            "line": line,
            "over_odds": -120,
            "under_odds": -120,
            "is_live": True,
        }
        for line in (6.5, 10.5, 25.5)
    ]
    other_book = [{**dk[0], "sportsbook": "theScore Bet", "player": "Other Player"}]

    for tsb_props in (None, other_book):
        stats = compute_match_stats(betr, dk, tsb_props=tsb_props)
        assert stats["matched_keys"] == 1, "the captured rungs run 7.5 to 24.5"
        assert stats["unmatched_betr_no_dk_bracket"] == 2


def test_compute_match_stats_interpolated_line_counts_as_matched():
    betr = [
        {
            "player": "Test Player",
            "market": "points",
            "line": 28.5,
            "over_odds": -120,
            "under_odds": -120,
        },
    ]
    dk = [
        {
            "player": "Test Player",
            "market": "points",
            "line": 27.5,
            "over_odds": -130,
            "under_odds": 100,
            "is_main_line": False,
        },
        {
            "player": "Test Player",
            "market": "points",
            "line": 29.5,
            "over_odds": -145,
            "under_odds": 110,
            "is_main_line": True,
        },
    ]

    stats = compute_match_stats(betr, dk)

    assert stats["matched_keys"] == 1
    assert stats["unmatched_betr_no_exact_sharp_line"] == 0


def test_persist_match_diagnostics_writes_report_files(tmp_path):
    betr = [
        {
            "player": "Test Player",
            "market": "points",
            "line": 20.5,
            "over_odds": -120,
            "under_odds": -120,
        },
    ]
    dk = [
        {
            "player": "Test Player",
            "market": "points",
            "line": 20.5,
            "over_odds": -110,
            "under_odds": -110,
        },
        {
            "player": "DK Only",
            "market": "rebounds",
            "line": 8.5,
            "over_odds": -110,
            "under_odds": -110,
        },
    ]

    stats = persist_match_diagnostics(tmp_path, betr, dk)

    assert stats["matched_keys"] == 1
    report = json.loads((tmp_path / "match_report.json").read_text(encoding="utf-8"))
    assert report["matched_keys"] == 1
    assert "generated_at" in report
    assert (tmp_path / "unmatched_betr.json").exists()


def test_report_of_a_one_league_board_counts_every_book_in_that_league(tmp_path):
    scenario = json.loads(
        (_FIXTURES / "scenarios" / "s2_multi_book_consensus.json").read_text(encoding="utf-8")
    )
    stats = persist_match_diagnostics(
        tmp_path,
        scenario["betr_props"],
        scenario["dk_props"],
        fd_props=scenario["fd_props"],
        tsb_props=scenario["tsb_props"],
    )

    report = json.loads((tmp_path / "match_report.json").read_text(encoding="utf-8"))
    assert report["by_league"] == {"MLB": stats}


def test_compute_match_stats_tsb_milestone_rung_counts_as_matched():
    betr = [
        {
            "player": "Jazz Chisholm Jr.",
            "market": "singles",
            "line": 0.5,
            "line_kind": "milestone",
            "over_odds": -160,
            "under_odds": 130,
            "league": "MLB",
        }
    ]
    tsb_light_over = [
        {
            "sportsbook": "theScore Bet",
            "player": "Jazz Chisholm Jr.",
            "market": "singles",
            "line": 0.5,
            "line_kind": "milestone",
            "over_odds": 110,
            "under_odds": None,
            "is_main_line": True,
            "milestone_threshold": 1,
            "league": "MLB",
        }
    ]

    stats = compute_match_stats(betr, [], tsb_props=tsb_light_over)

    assert stats["matched_keys"] == 1, (
        "a theScore Bet milestone rung at the Betr line is admitted at any price, "
        "so the Betr prop counts as matched"
    )
    assert stats["unmatched_betr"] == 0


_SHAI_BETR = {"player": "Shai", "market": "points", "line": 30.5, "over_odds": -120, "under_odds": -120}
_SHAI_SHARP = {**_SHAI_BETR, "over_odds": -110, "under_odds": -110}


@pytest.mark.parametrize("book", ["DraftKings", "FanDuel", "theScore Bet"])
def test_one_line_at_two_prices_counts_as_no_market_for_every_book(book):
    two_prices = [
        {**_SHAI_SHARP, "sportsbook": book, "over_odds": over_odds} for over_odds in (-110, -140)
    ]
    props = {name: two_prices if name == book else [] for name in ("DraftKings", "FanDuel", "theScore Bet")}

    stats = compute_match_stats(
        [_SHAI_BETR],
        props["DraftKings"],
        fanduel_props=props["FanDuel"],
        tsb_props=props["theScore Bet"],
    )

    assert stats["unmatched_betr"] == stats["unmatched_betr_no_dk_market"] == 1


def test_unmatched_report_lists_each_books_lines_under_that_book():
    def ladder(book: str, ou_line: float, milestone_line: float) -> list[dict]:
        row = {**_SHAI_SHARP, "sportsbook": book}
        return [
            {**row, "line": ou_line},
            {**row, "line": milestone_line, "line_kind": "milestone", "under_odds": None},
        ]

    [unmatched] = list_unmatched_betr_props(
        [_SHAI_BETR],
        ladder("DraftKings", 20.5, 21.5),
        fanduel_props=ladder("FanDuel", 22.5, 23.5),
        tsb_props=ladder("theScore Bet", 24.5, 25.5),
    )

    assert unmatched["dk_lines_available"] == [20.5, 21.5]
    assert unmatched["fd_lines_available"] == [22.5, 23.5]
    assert unmatched["tsb_lines_available"] == [24.5, 25.5]


def _dk_points_milestone_rows() -> list[dict]:
    payload = json.loads(
        (_FIXTURES / "dk_markets_nba_pregame_points_milestone_35151198.json").read_text(
            encoding="utf-8"
        )
    )
    raw = flatten_milestone_markets_response(
        payload,
        event_id="35151198",
        market="points",
        prop_subcategory_id=subcategories_for_league("nba").pregame.milestone["points"],
    )
    return normalize_platform("draftkings", raw)


def _fd_event_rows() -> list[dict]:
    raw: list[dict] = []
    for market in ("points", "rebounds", "assists"):
        payload = json.loads(
            (_FIXTURES / f"fd_event_35639109_player_{market}.json").read_text(encoding="utf-8")
        )
        raw += flatten_event_page_response(
            payload, event_id="35639109", tab=f"player-{market}"
        )
    return normalize_platform("fanduel", raw)


def test_books_count_player_markets_not_rows():
    dk = _dk_points_milestone_rows()
    fd = _fd_event_rows()

    stats = compute_match_stats([], dk, fanduel_props=fd)

    assert stats["dk_player_markets"] == 15, "capture lists 15 '<player> Points' markets"
    assert stats["fd_player_markets"] == 7, (
        "captures list Wembanyama points, rebounds, assists, Castle alt assists, "
        "and 25+ points for Gilgeous-Alexander, Castle and Fox"
    )
    assert stats["dk_props"] > stats["dk_player_markets"]
    assert stats["tsb_player_markets"] == 0
