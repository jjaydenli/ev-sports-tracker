"""What the ``./ev`` table says. Colour and layout are pinned whole by ``test_run_output_golden``."""

from config.team_abbrev import TEAM_ABBR_ALIASES, TEAM_FULL_NAME_TO_ABBR
from core.ev_display import (
    EV_TABLE_HEADERS,
    EV_TABLE_WIDTHS,
    MARKET_ABBREV,
    format_ev_opportunity_row,
)
from core.line_adjustment import EV_ELIGIBLE_ADJUSTMENT_METHODS


def _cells(row: dict) -> dict[str, str]:
    cells = format_ev_opportunity_row(row).split("|")
    return {header: cell.strip() for header, cell in zip(EV_TABLE_HEADERS, cells, strict=True)}


# A Stat label equal to a team code is ambiguous against the Game column — "[TB]@NYY | ▲ | TB".
# Allowlisted only when the stat and the team can never share a row, i.e. different sports.
_BENIGN_TEAM_CODE_COLLISIONS = {
    "steals": "basketball-only stat; STL is the MLB Cardinals",
}


def test_market_labels_fit_the_column_and_name_one_market_each():
    stat_width = EV_TABLE_WIDTHS[EV_TABLE_HEADERS.index("Stat")]
    teams = set(TEAM_FULL_NAME_TO_ABBR.values()) | set(TEAM_ABBR_ALIASES)
    seen: dict[str, str] = {}
    for market, abbrev in MARKET_ABBREV.items():
        assert len(abbrev) <= stat_width, f"{market}->{abbrev} overflows Stat"
        assert abbrev not in seen, f"{market} and {seen[abbrev]} both render {abbrev!r}"
        assert abbrev not in teams or market in _BENIGN_TEAM_CODE_COLLISIONS, (
            f"{market}->{abbrev} renders as a team code; spell it out (as total_bases->BASES) "
            f"or allowlist with a reason if the stat and team cannot share a row"
        )
        seen[abbrev] = market


def test_src_says_whether_the_sharp_price_is_quoted_inferred_or_adjusted():
    expected = {
        **dict.fromkeys(
            ("exact", "dk_alt", "fd_exact", "fd_alt", "espn_exact", "espn_alt"), "exact"
        ),
        "milestone_exact": "ms◆",
        **dict.fromkeys(
            ("dk_interpolated", "fd_interpolated", "espn_interpolated", "milestone_interpolated"),
            "adj",
        ),
        "multi_book_consensus": "exact·3",
    }
    unlabelled = EV_ELIGIBLE_ADJUSTMENT_METHODS - set(expected)
    assert not unlabelled, f"the engine ranks these with no expected Src label: {unlabelled}"
    for method, label in expected.items():
        row = {"line_source": method, "sharp_books": ["DraftKings", "FanDuel", "ESPN"]}
        assert _cells(row)["Src"] == label, method

    lone_book = {"line_source": "multi_book_consensus", "sharp_books": ["DraftKings"]}
    assert _cells(lone_book)["Src"] == "exact"
    assert _cells({"line_source": "some_future_method"})["Src"] == "?"


def test_averaged_row_src_names_its_weakest_member():
    cases = {
        ("exact", "fd_alt"): "exact·2",
        ("exact", "milestone_exact"): "ms◆",
        ("exact", "fd_interpolated"): "adj",
        ("milestone_exact", "milestone_interpolated"): "adj",
    }
    for sources, label in cases.items():
        sharp_by_book = dict(zip(("DraftKings", "FanDuel"), sources, strict=True))
        row = {
            "line_source": "multi_book_consensus",
            "sharp_books": list(sharp_by_book),
            "sharp_by_book": sharp_by_book,
        }
        assert _cells(row)["Src"] == label, sources


def test_row_prints_each_field_under_its_header():
    row = {
        "player": "Shai Gilgeous-Alexander",
        "league": "nba",
        "game": "OKC@DAL",
        "team": "DAL",
        "side": "under",
        "market": "points",
        "line": 29.5,
        "side_hit_pct": 52.4,
        "ev_pct": 3.2,
        "dk_over_odds": -130,
        "dk_under_odds": 110,
        "fd_over_odds": -125,
        "fd_under_odds": 105,
        "espn_over_odds": -165,
        "espn_under_odds": None,
        "espn_milestone_one_sided": True,
        "line_source": "multi_book_consensus",
        "sharp_books": ["DraftKings", "FanDuel"],
        "is_live": True,
    }
    stack = EV_TABLE_HEADERS[2]
    assert _cells(row) == {
        "Player": "Shai Gilgeous-A…",
        "Lg": "NBA",
        stack: "",
        "Game": "OKC@[DAL]",
        "O/U": "▼",
        "Stat": "PTS",
        "Line": "29.5",
        "Hit%": "52.4%",
        "EV%": "+3.2",
        "DraftKings": "-130/+110",
        "FanDuel": "-125/+105",
        "ESPN BET": "-165/◆",
        "Src": "exact·2",
        "Live": "L",
    }


def test_missing_values_print_a_dash_and_ev_never_reads_minus_zero():
    cells = _cells({"player": "Test Player", "side": "over", "market": "points"})
    blank = ("Lg", "Game", "Line", "Hit%", "EV%", "DraftKings", "FanDuel", "ESPN BET", "Live")
    assert {header: cells[header] for header in blank} == dict.fromkeys(blank, "—")

    assert _cells({"ev_pct": -0.04})["EV%"] == "+0.0"
