import pytest

from core.pipeline_artifacts import unscraped_leagues
from core.scrape_result import ScrapeResult

DFS = ("betr",)
BOOKS = ("dk", "fd", "espn")


def _coverage(*entries: tuple[str, str, str]) -> dict[str, dict]:
    results = [
        ScrapeResult(
            source=source,
            league=league,
            status=status,  # type: ignore[arg-type]
            prop_count=3 if status == "ok" else 0,
            reason="not_configured" if status == "skipped" else None,
        )
        for source, league, status in entries
    ]
    return {result.coverage_key: result.to_dict() for result in results}


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        pytest.param(
            [("betr", "NBA", "failed"), ("dk", "NBA", "ok"), ("fd", "NBA", "ok")],
            ["NBA"],
            id="dfs-failed",
        ),
        pytest.param(
            [("betr", "NBA", "ok"), ("dk", "NBA", "failed"), ("fd", "NBA", "failed"),
             ("espn", "NBA", "skipped")],
            ["NBA"],
            id="every-book-that-ran-failed",
        ),
        pytest.param(
            [("betr", "NBA", "ok"), ("dk", "NBA", "failed"), ("fd", "NBA", "no_events")],
            [],
            id="one-book-failed-one-answered",
        ),
        pytest.param(
            [("betr", "WNBA", "ok"), ("dk", "WNBA", "skipped"), ("espn", "WNBA", "skipped")],
            [],
            id="no-book-ran",
        ),
        pytest.param(
            [("betr", "NBA", "no_events"), ("dk", "NBA", "failed"), ("fd", "NBA", "failed")],
            [],
            id="dfs-no-events-books-failed",
        ),
        pytest.param(
            [("betr", "WNBA", "failed"), ("dk", "WNBA", "ok"),
             ("betr", "NBA", "ok"), ("dk", "NBA", "failed"), ("fd", "NBA", "failed"),
             ("betr", "MLB", "ok"), ("dk", "MLB", "ok"), ("fd", "MLB", "ok")],
            ["NBA", "WNBA"],
            id="unscraped-leagues-sorted-scraped-one-left-out",
        ),
    ],
)
def test_unscraped_leagues(entries, expected):
    assert unscraped_leagues(_coverage(*entries), DFS, BOOKS) == expected
