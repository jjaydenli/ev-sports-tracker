import asyncio
import io
import json
import os
import re
import shutil
import signal
import sys
import threading
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from loguru import logger

from config.pipeline_sources import BOOK_SOURCES, DFS_SOURCES, PIPELINE_LEAGUES
from core.ev_pipeline import (
    BETR_NORMALIZED,
    DK_NORMALIZED,
    FD_NORMALIZED,
    TSB_NORMALIZED,
    load_comparison_inputs,
)
from core.ev_run_diff import EV_DIFF_FILENAME
from core.pipeline_artifacts import (
    LAST_GOOD_BOARD_DIRNAME,
    PRICED_BOARD_FILENAME,
    SCRAPE_COVERAGE_FILENAME,
    load_wrapped_board,
    save_wrapped_board,
    write_scrape_coverage,
)
from core.pipeline_runner import configure_logging, main, run_refresh
from core.scrape_result import ScrapeResult
from scrapers.dfs.betr.betr_auth import BetrAuthError
from web.publish import build_run_payload


def _write_wrapped_normalized(tmp_path, betr_count: int, dk_count: int, *, run_id: str = "test-run") -> None:
    betr = [
        {
            "sportsbook": "Betr",
            "player": f"Player {index}",
            "market": "points",
            "line": 10.5 + index,
            "league": "NBA",
            "over_odds": -120,
            "under_odds": -120,
        }
        for index in range(betr_count)
    ]
    dk = [
        {
            "sportsbook": "DraftKings",
            "player": f"Player {index}",
            "market": "points",
            "line": 10.5 + index,
            "league": "NBA",
            "over_odds": -110,
            "under_odds": -110,
        }
        for index in range(dk_count)
    ]
    save_wrapped_board(tmp_path / BETR_NORMALIZED, run_id=run_id, props=betr)
    save_wrapped_board(tmp_path / DK_NORMALIZED, run_id=run_id, props=dk)


def _ok_result(source: str, league: str, count: int) -> ScrapeResult:
    if source == "dk":
        props = [
            {
                "sportsbook": "DraftKings",
                "player": f"DK Player {index}",
                "market": "hits" if league == "MLB" else "points",
                "line": 1.5 + index if league == "MLB" else 10.5 + index,
                "league": league,
                "over_odds": -110,
                "under_odds": -110,
            }
            for index in range(count)
        ]
    elif source == "fd":
        props = [
            {
                "sportsbook": "FanDuel",
                "player": f"FD Player {index}",
                "market": "hits" if league == "MLB" else "points",
                "line": 1.5 + index if league == "MLB" else 10.5 + index,
                "league": league,
                "over_odds": -115,
                "under_odds": -105,
            }
            for index in range(count)
        ]
    elif source == "tsb":
        props = [
            {
                "sportsbook": "theScore Bet",
                "player": f"theScore Bet Player {index}",
                "market": "hits" if league == "MLB" else "points",
                "line": 1.5 + index if league == "MLB" else 10.5 + index,
                "league": league,
                "over_odds": -118,
                "under_odds": -102,
            }
            for index in range(count)
        ]
    else:
        betr_key = "HITS" if league == "MLB" else "POINTS"
        betr_value = 1.5 if league == "MLB" else 10.5
        props = [
            {
                "player": f"Betr Player {index}",
                "key": betr_key,
                "type": "REGULAR",
                "value": betr_value + index,
                "market_id": f"betr-{league}-{index}",
                "league": league,
                "allowed_options": [
                    {"market_option_id": "1", "outcome": "OVER"},
                    {"market_option_id": "2", "outcome": "UNDER"},
                ],
            }
            for index in range(count)
        ]
    return ScrapeResult(
        source=source,
        league=league,
        status="ok",
        prop_count=count,
        props=props,
    )


def _no_events(source: str, league: str) -> ScrapeResult:
    return ScrapeResult(source=source, league=league, status="no_events")


def _skipped(source: str, league: str) -> ScrapeResult:
    return ScrapeResult(
        source=source,
        league=league,
        status="skipped",
        reason="not_configured",
    )


def test_write_scrape_coverage_failed_replace_keeps_previous_file(tmp_path, monkeypatch):
    path = tmp_path / SCRAPE_COVERAGE_FILENAME
    previous = b'{"run_id": "prior-run"}'
    path.write_bytes(previous)

    def failing_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr("core.pipeline_artifacts.os.replace", failing_replace)
    with pytest.raises(OSError, match="disk full"):
        write_scrape_coverage(
            path,
            run_id="new-run",
            mode="full",
            dfs_sources=("betr",),
            book_sources=("tsb",),
            leagues=("NBA",),
            sources={"tsb:NBA": {"status": "ok", "prop_count": 3}},
            ev_eligible=True,
        )

    assert path.read_bytes() == previous
    assert [entry.name for entry in tmp_path.iterdir()] == [SCRAPE_COVERAGE_FILENAME]


def _one_ev_row_per_player(source: str, league: str, count: int) -> ScrapeResult:
    result = _ok_result(source, league, count)
    for index, prop in enumerate(result.props):
        prop["player"] = f"Player {index}"
        prop["event_start"] = "2026-11-20T00:10:00+00:00"
    return result


@pytest.mark.parametrize(
    ("flags", "expected_rows", "expected_leagues", "expected_books"),
    [
        (
            ["--top-n", "all", "--books", "dk,fd,tsb"],
            16 * len(PIPELINE_LEAGUES),
            list(PIPELINE_LEAGUES),
            ["dk", "fd", "tsb"],
        ),
        (["--top-n", "1", "--books", "dk", "--leagues", "mlb", "--WNBA"], 1, ["MLB", "WNBA"], ["dk"]),
        (["--min-ev", "0.5", "--nba"], 0, ["NBA"], list(BOOK_SOURCES)),
    ],
    ids=["hosted-board-flags-lift-the-default-cap", "top-n-and-leagues", "min-ev"],
)
@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_cli_flags_reach_the_board(
    mock_preflight, mock_scrape, tmp_path, flags, expected_rows, expected_leagues, expected_books
):
    async def fake_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        return _one_ev_row_per_player(source, league, 16)

    mock_scrape.side_effect = fake_scrape

    with pytest.raises(SystemExit) as exc:
        main([*flags, "--data-dir", str(tmp_path)])

    assert exc.value.code == 0
    _, rows = load_wrapped_board(tmp_path / PRICED_BOARD_FILENAME)
    assert len(rows) == expected_rows
    coverage = json.loads((tmp_path / SCRAPE_COVERAGE_FILENAME).read_text(encoding="utf-8"))
    assert (coverage["leagues"], coverage["books"]) == (expected_leagues, expected_books)


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM], ids=["ctrl-c", "stop"])
@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_interrupted_main_exits_130_with_one_line(mock_preflight, mock_scrape, tmp_path, sig):
    signalled = False

    async def fake_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        nonlocal signalled
        if not signalled:
            signalled = True
            signal.raise_signal(sig)
        await asyncio.sleep(5)
        return _ok_result(source, league, 1)

    def sigterm_not_routed(*_args):
        raise AssertionError("SIGTERM not routed")

    mock_scrape.side_effect = fake_scrape
    output = io.StringIO()
    saved_sigterm = signal.signal(signal.SIGTERM, sigterm_not_routed)
    try:
        with (
            patch(
                "core.pipeline_runner.configure_logging",
                lambda: configure_logging(output),
            ),
            pytest.raises(SystemExit) as exc,
        ):
            main(["--books", "dk", "--nba", "--data-dir", str(tmp_path)])
    finally:
        signal.signal(signal.SIGTERM, saved_sigterm)

    assert exc.value.code == 130
    text = output.getvalue()
    assert [line for line in text.splitlines() if "run stopped by interrupt" in line] == [
        "WARNING  run stopped by interrupt"
    ], text
    assert "Traceback" not in text


@patch("core.pipeline_runner._preflight_betr_auth")
def test_run_refresh_skip_scrape_writes_ev(mock_preflight, tmp_path):
    _write_wrapped_normalized(tmp_path, betr_count=2, dk_count=2)


    code = run_refresh(data_dir=tmp_path, skip_scrape=True)

    assert code == 0
    mock_preflight.assert_not_called()
    assert (tmp_path / "match_report.json").exists()
    output = tmp_path / PRICED_BOARD_FILENAME
    assert output.exists()


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_run_refresh_full_scrape_all_leagues(mock_preflight, mock_scrape, tmp_path):
    props_per_scrape = 2

    async def fake_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        return _ok_result(source, league, props_per_scrape)

    mock_scrape.side_effect = fake_scrape


    code = run_refresh(data_dir=tmp_path)

    assert code == 0
    sources = DFS_SOURCES + BOOK_SOURCES
    assert mock_scrape.await_count == len(sources) * len(PIPELINE_LEAGUES)
    _, betr = load_wrapped_board(tmp_path / BETR_NORMALIZED)
    assert len(betr) == props_per_scrape * len(PIPELINE_LEAGUES)
    coverage = json.loads((tmp_path / "scrape_coverage.json").read_text(encoding="utf-8"))
    assert coverage["leagues"] == list(PIPELINE_LEAGUES)
    assert coverage["sources"]["fd:MLB"]["status"] == "ok"


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_scrape_only_keeps_the_priced_board(mock_preflight, mock_scrape, tmp_path):
    mock_scrape.side_effect = lambda source, league, **_kwargs: _ok_result(source, league, 1)
    save_wrapped_board(tmp_path / PRICED_BOARD_FILENAME, run_id="prior-run", props=[])

    code = run_refresh(data_dir=tmp_path, scrape_only=True, leagues=("NBA",))

    assert code == 0
    assert load_wrapped_board(tmp_path / PRICED_BOARD_FILENAME)[0] == "prior-run"


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_run_refresh_logs_each_failed_source_with_its_error(
    mock_preflight, mock_scrape, tmp_path
):
    async def fake_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        if source == "tsb":
            return ScrapeResult(source="tsb", league=league, status="failed", error="boom")
        return _ok_result(source, league, 1)

    mock_scrape.side_effect = fake_scrape


    records: list = []
    sink_id = logger.add(lambda message: records.append(message.record), level="INFO")
    try:
        code = run_refresh(
            data_dir=tmp_path, scrape_only=True, books=("dk", "tsb"), leagues=("NBA",)
        )
    finally:
        logger.remove(sink_id)

    assert code == 0
    warnings = [r["message"] for r in records if r["level"].name == "WARNING"]
    assert any("tsb:NBA" in m and "boom" in m for m in warnings), warnings
    assert not any("dk:NBA" in m or "betr:NBA" in m for m in warnings), warnings


def _write_stale_dk_board(tmp_path, *, run_id: str = "stale-run") -> None:
    dk = [
        {
            "sportsbook": "DraftKings",
            "player": "Stale Player",
            "market": "hits",
            "line": 1.5,
            "league": "MLB",
            "over_odds": -110,
            "under_odds": -110,
        }
    ]
    save_wrapped_board(tmp_path / DK_NORMALIZED, run_id=run_id, props=dk)


def _fd_ok_result(league: str, count: int) -> ScrapeResult:
    props = [
        {
            "sportsbook": "FanDuel",
            "player": f"FD Player {index}",
            "market": "hits",
            "line": 1.5 + index,
            "league": league,
            "over_odds": -115,
            "under_odds": -105,
        }
        for index in range(count)
    ]
    return ScrapeResult(
        source="fd",
        league=league,
        status="ok",
        prop_count=count,
        props=props,
    )


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_run_refresh_fd_only_ignores_stale_dk_board(mock_preflight, mock_scrape, tmp_path):
    _write_stale_dk_board(tmp_path)

    async def fake_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        if source == "betr" and league == "MLB":
            return _ok_result("betr", league, 2)
        if source == "fd" and league == "MLB":
            return _fd_ok_result(league, 1)
        return _no_events(source, league)

    mock_scrape.side_effect = fake_scrape


    code = run_refresh(data_dir=tmp_path, books=("fd",), leagues=("MLB",))

    assert code == 0
    assert (tmp_path / PRICED_BOARD_FILENAME).exists()
    _, stale_dk = load_wrapped_board(tmp_path / DK_NORMALIZED)
    assert len(stale_dk) == 1


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_a_failed_books_old_board_does_not_stop_the_other_book_pricing(
    mock_preflight, mock_scrape, tmp_path
):
    _write_stale_dk_board(tmp_path)

    async def scrape_with_dk_down(source: str, league: str, **_kwargs) -> ScrapeResult:
        if source == "dk":
            return ScrapeResult(source=source, league=league, status="failed", error="down")
        return _one_ev_row_per_player(source, league, 1)

    mock_scrape.side_effect = scrape_with_dk_down

    assert run_refresh(data_dir=tmp_path, books=("dk", "fd"), leagues=("NBA",)) == 0
    _, rows = load_wrapped_board(tmp_path / PRICED_BOARD_FILENAME)
    assert [row["player"] for row in rows] == ["Player 0"]


def test_load_comparison_inputs_rejects_an_active_source_from_an_older_run(tmp_path):
    _write_wrapped_normalized(tmp_path, betr_count=1, dk_count=1, run_id="current-run")
    _write_stale_dk_board(tmp_path)

    with pytest.raises(ValueError, match="dk normalized run_id mismatch"):
        load_comparison_inputs(
            tmp_path, expected_run_id="current-run", active_sources=("betr", "dk")
        )


@pytest.mark.parametrize(
    ("betr_players", "book_players", "expected"),
    [
        pytest.param(["Cameron Johnson"], ["Cam Johnson"], ["Cameron Johnson"], id="book-shorter"),
        pytest.param(["Nic Claxton"], ["Nicolas Claxton"], ["Nic Claxton"], id="book-longer"),
        pytest.param(
            ["Willson Contreras"], ["William Contreras"], ["William Contreras"], id="same-start-only"
        ),
        pytest.param(
            ["William Contreras", "Willson Contreras"],
            ["Will Contreras"],
            ["Will Contreras"],
            id="edited-fits-two",
        ),
        pytest.param(
            ["Cameron Johnson"],
            ["Cameron Johnson", "Cam Johnson"],
            ["Cameron Johnson", "Cam Johnson"],
            id="edited-book-lists-both",
        ),
        pytest.param(["Cameron Johnson"], ["Cam Thomas"], ["Cam Thomas"], id="other-last-name"),
        pytest.param(
            ["Cam Johnson", "Cameron Johnson"],
            ["Cam Johnson"],
            ["Cam Johnson"],
            id="edited-betr-lists-both",
        ),
        pytest.param(
            ["Cameron Dončić"],
            ["Cam Doncic Jr."],
            ["Cameron Dončić"],
            id="edited-accent-and-suffix",
        ),
    ],
)
def test_loaded_book_players_take_betrs_first_name_only_when_one_fits(
    tmp_path, betr_players, book_players, expected
):
    boards = {BETR_NORMALIZED: betr_players} | dict.fromkeys(
        (DK_NORMALIZED, FD_NORMALIZED, TSB_NORMALIZED), book_players
    )
    for filename, players in boards.items():
        save_wrapped_board(
            tmp_path / filename, run_id="run", props=[{"player": player} for player in players]
        )

    _, *books = load_comparison_inputs(tmp_path)

    assert [[prop["player"] for prop in props] for props in books] == [expected] * 3


def _assert_empty_run(tmp_path) -> None:

    coverage = json.loads((tmp_path / SCRAPE_COVERAGE_FILENAME).read_text(encoding="utf-8"))
    board_run_id, rows = load_wrapped_board(tmp_path / PRICED_BOARD_FILENAME)
    assert (board_run_id, rows) == (coverage["run_id"], [])
    saved_run_id, _ = load_wrapped_board(tmp_path / LAST_GOOD_BOARD_DIRNAME / PRICED_BOARD_FILENAME)
    assert saved_run_id == coverage["run_id"]
    assert build_run_payload(tmp_path, exit_code=0)["outcome"] == "empty"


@pytest.mark.parametrize(
    ("betr_status", "book_status"),
    [
        pytest.param("no_events", "no_events", id="no-dfs-props"),
        pytest.param("no_events", "failed", id="no-dfs-props-book-failed"),
        pytest.param("ok", "no_events", id="no-book-lines"),
    ],
)
@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_run_refresh_confirmed_empty_exits_0_with_an_empty_board(
    mock_preflight, mock_scrape, tmp_path, betr_status, book_status
):
    async def fake_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        status = betr_status if source in DFS_SOURCES else book_status
        if status == "ok":
            return _ok_result(source, league, 2)
        return ScrapeResult(source=source, league=league, status=status)

    mock_scrape.side_effect = fake_scrape


    assert run_refresh(data_dir=tmp_path, leagues=("NBA",)) == 0
    _assert_empty_run(tmp_path)


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_run_refresh_fails_when_every_book_that_ran_failed(mock_preflight, mock_scrape, tmp_path):
    async def fake_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        if source in DFS_SOURCES:
            return _ok_result(source, league, 2)
        if source == "tsb":
            return _skipped(source, league)
        return ScrapeResult(source=source, league=league, status="failed", error="blocked")

    mock_scrape.side_effect = fake_scrape
    save_wrapped_board(tmp_path / PRICED_BOARD_FILENAME, run_id="prior-run", props=[])

    assert run_refresh(data_dir=tmp_path, leagues=("NBA",)) == 1
    assert not (tmp_path / PRICED_BOARD_FILENAME).exists()


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_run_refresh_zero_rows_with_an_unscraped_league_fails(mock_preflight, mock_scrape, tmp_path):

    async def fake_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        if league == "NBA" and source not in DFS_SOURCES:
            return ScrapeResult(source=source, league=league, status="failed", error="blocked")
        return _ok_result(source, league, 2)

    mock_scrape.side_effect = fake_scrape


    assert run_refresh(data_dir=tmp_path, leagues=("NBA", "MLB"), top_n=None) == 1
    assert build_run_payload(tmp_path, exit_code=0)["outcome"] == "failed"


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_run_refresh_serializes_overlapping_writers(mock_preflight, mock_scrape, tmp_path):
    """Two concurrent run_refresh calls must not race wipe/persist/load."""
    async def fake_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        if source in {"betr", "dk"} and league == "MLB":
            return _ok_result(source, league, 2)
        return _no_events(source, league)

    mock_scrape.side_effect = fake_scrape


    results: dict[str, object] = {}

    def _run(label: str) -> None:
        try:
            results[label] = run_refresh(
                data_dir=tmp_path, books=("dk",), leagues=("MLB",)
            )
        except Exception as exc:  # noqa: BLE001 — capture for assertion
            results[label] = exc

    t1 = threading.Thread(target=_run, args=("a",))
    t2 = threading.Thread(target=_run, args=("b",))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert results["a"] == 0
    assert results["b"] == 0
    run_id, betr = load_wrapped_board(tmp_path / BETR_NORMALIZED)
    assert run_id
    assert betr


@pytest.mark.parametrize(
    "ensure_behavior",
    [
        # Refresh grant rejected (dead refresh token): ensure_betr_token raises.
        {"side_effect": BetrAuthError("keycloak token request failed: 400 invalid_grant")},
        # A token comes back but fails validation (empty): previously an uncaught traceback.
        {"return_value": ""},
    ],
    ids=["refresh_rejected", "token_fails_validation"],
)
@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
def test_run_refresh_betr_auth_failure_keeps_prior_board(
    mock_scrape, ensure_behavior, tmp_path
):
    """Dead Betr auth must not wipe the last good board, and must record why it stopped."""
    _write_wrapped_normalized(tmp_path, betr_count=1, dk_count=1, run_id="prior-run")
    save_wrapped_board(tmp_path / PRICED_BOARD_FILENAME, run_id="prior-run", props=[])


    with patch(
        "core.pipeline_runner.ensure_betr_token", new_callable=AsyncMock, **ensure_behavior
    ):
        code = run_refresh(data_dir=tmp_path)

    assert code == 1
    mock_scrape.assert_not_awaited()
    assert load_wrapped_board(tmp_path / PRICED_BOARD_FILENAME)[0] == "prior-run"
    assert load_wrapped_board(tmp_path / BETR_NORMALIZED)[0] == "prior-run"
    coverage = json.loads((tmp_path / "scrape_coverage.json").read_text(encoding="utf-8"))
    assert coverage["ev"] == {"eligible": False, "previous_run_id": "prior-run"}
    for league in PIPELINE_LEAGUES:
        entry = coverage["sources"][f"betr:{league}"]
        assert (entry["status"], entry["reason"]) == ("failed", "auth")
        assert entry["error"]


def _matched_nba(source: str, league: str, **_kwargs) -> ScrapeResult:
    """One Betr prop and one DraftKings prop on the same NBA player and game: one EV row."""
    if league != "NBA" or source not in {"betr", "dk"}:
        return _no_events(source, league)
    return _one_ev_row_per_player(source, league, 1)


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_run_refresh_saves_every_completed_board_even_an_empty_one(
    mock_preflight, mock_scrape, tmp_path
):

    saved = tmp_path / LAST_GOOD_BOARD_DIRNAME
    names = (SCRAPE_COVERAGE_FILENAME, PRICED_BOARD_FILENAME)

    async def matched(source: str, league: str, **kwargs) -> ScrapeResult:
        return _matched_nba(source, league, **kwargs)

    mock_scrape.side_effect = matched
    assert run_refresh(data_dir=tmp_path, top_n=None) == 0
    first_run_id, rows = load_wrapped_board(tmp_path / PRICED_BOARD_FILENAME)
    assert len(rows) == 1
    first = {name: (tmp_path / name).read_bytes() for name in names}
    assert {name: (saved / name).read_bytes() for name in names} == first

    async def unmatched(source: str, league: str, **_kwargs) -> ScrapeResult:
        return _ok_result(source, league, 1) if league == "NBA" else _no_events(source, league)

    mock_scrape.side_effect = unmatched
    assert run_refresh(data_dir=tmp_path, top_n=None) == 0
    second_run_id, rows = load_wrapped_board(tmp_path / PRICED_BOARD_FILENAME)
    assert rows == [] and second_run_id != first_run_id
    second = {name: (tmp_path / name).read_bytes() for name in names}
    assert {name: (saved / name).read_bytes() for name in names} == second


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_a_league_that_raises_fails_the_run_and_is_not_reported_as_the_last_run(
    mock_preflight, mock_scrape, tmp_path
):
    async def scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        return _one_ev_row_per_player(source, league, 1)

    mock_scrape.side_effect = scrape
    assert run_refresh(data_dir=tmp_path, top_n=None) == 0
    good_run_id = build_run_payload(tmp_path, exit_code=0)["run_id"]

    async def scrape_crashing_on_nba(source: str, league: str, **_kwargs) -> ScrapeResult:
        if league == "NBA":
            raise RuntimeError("boom")
        return _one_ev_row_per_player(source, league, 1)

    mock_scrape.side_effect = scrape_crashing_on_nba
    exit_code = run_refresh(data_dir=tmp_path, top_n=None)

    assert exit_code == 1
    crashed_run = build_run_payload(tmp_path, exit_code=exit_code)
    assert crashed_run["outcome"] == "failed"
    assert crashed_run["run_id"] != good_run_id


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_scraping_run_diffs_its_own_leagues_against_the_last_completed_run(
    mock_preflight, mock_scrape, tmp_path
):
    players = {"betr": 2, "dk": 2}

    async def scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        if source not in players:
            return _no_events(source, league)
        return _one_ev_row_per_player(source, league, players[source])

    async def failed(source: str, league: str, **_kwargs) -> ScrapeResult:
        return ScrapeResult(source=source, league=league, status="failed", error="down")

    diff_path = tmp_path / EV_DIFF_FILENAME
    mock_scrape.side_effect = scrape
    assert run_refresh(data_dir=tmp_path, leagues=("NBA", "MLB"), top_n=None) == 0
    assert not diff_path.exists()

    mock_scrape.side_effect = failed
    assert run_refresh(data_dir=tmp_path, leagues=("NBA", "MLB"), top_n=None) == 1

    players = {"betr": 3, "dk": 3}
    mock_scrape.side_effect = scrape
    assert run_refresh(data_dir=tmp_path, leagues=("NBA",), top_n=None) == 0

    diff = json.loads(diff_path.read_text(encoding="utf-8"))
    assert [row["player"] for row in diff["new"]] == ["Player 2"]
    assert diff["removed"] == []


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_progress_counts_every_step(mock_preflight, mock_scrape, tmp_path):
    async def fake_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        return _ok_result(source, league, 2)

    mock_scrape.side_effect = fake_scrape

    records: list = []
    sink_id = logger.add(lambda message: records.append(message.record), level="INFO")
    try:
        code = run_refresh(data_dir=tmp_path, leagues=("NBA", "MLB"))
    finally:
        logger.remove(sink_id)

    assert code == 0
    steps = [r["message"] for r in records if r["message"].startswith("[")]
    assert steps == [
        "[1/4] scrape NBA",
        "[2/4] scrape MLB",
        "[3/4] normalize",
        "[4/4] match and price",
    ]


def test_cli_prints_progress_bare_and_the_live_board_echoes_every_problem_line(monkeypatch):
    monkeypatch.delenv("LOGURU_LEVEL", raising=False)
    out = io.StringIO()
    configure_logging(out)
    try:
        logger.debug("normalize dk: 1,315 rows")
        logger.info("[1/4] scrape NBA")
        logger.warning("dk:NBA failed: blocked")
        logger.error("betr auth failed: expired")
    finally:
        logger.remove()
        logger.add(sys.__stderr__)
    problems = ["WARNING  dk:NBA failed: blocked", "ERROR    betr auth failed: expired"]
    lines = out.getvalue().splitlines()
    assert lines == ["[1/4] scrape NBA", *problems]

    workflow = Path(__file__).resolve().parents[3] / ".github/workflows/live-board.yml"
    grep_line = next(line for line in workflow.read_text().splitlines() if "grep -E" in line)
    pattern = re.compile(grep_line.split("'")[1])
    assert [line for line in lines if pattern.search(line)] == problems


def test_cli_tags_debug_lines_so_the_default_run_shows_what_it_hides(monkeypatch):
    monkeypatch.setenv("LOGURU_LEVEL", "DEBUG")
    out = io.StringIO()
    configure_logging(out)
    try:
        logger.debug("normalize dk: 1,315 rows")
        logger.debug("block header:\nrow one\nrow two")
        logger.info("[1/4] scrape NBA")
    finally:
        logger.remove()
        logger.add(sys.__stderr__)
    lines = out.getvalue().splitlines()
    assert lines == [
        "DEBUG    normalize dk: 1,315 rows",
        "",
        "DEBUG    block header:",
        "         row one",
        "         row two",
        "[1/4] scrape NBA",
    ]


def _write_priced_boards(
    tmp_path, players: list[str], *, dk_over: int = -140, line: float = 20.5
) -> None:
    def prop(book: str, player: str, over: int, under: int) -> dict:
        return {"sportsbook": book, "player": player, "market": "points", "line": line,
                "over_odds": over, "under_odds": under, "event_start": "2026-06-19T23:00:00.000Z"}

    save_wrapped_board(tmp_path / BETR_NORMALIZED, run_id="test-run",
                       props=[prop("Betr", player, -120, -120) for player in players])
    save_wrapped_board(tmp_path / DK_NORMALIZED, run_id="test-run",
                       props=[prop("DraftKings", player, dk_over, 120) for player in players])


def test_include_flat_lines_flag_puts_a_whole_number_line_on_the_board(tmp_path):
    _write_priced_boards(tmp_path, ["Test Player"], line=20.0)

    with pytest.raises(SystemExit) as exc:
        main(["--skip-scrape", "--include-flat-lines", "--data-dir", str(tmp_path)])

    assert exc.value.code == 0
    _, rows = load_wrapped_board(tmp_path / PRICED_BOARD_FILENAME)
    assert [row["line"] for row in rows] == [20.0]


class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


def _cli_run_output(monkeypatch, tmp_path) -> list[str]:
    monkeypatch.delenv("LOGURU_LEVEL", raising=False)
    _write_priced_boards(tmp_path, ["Test Player"])
    run_refresh(data_dir=tmp_path, skip_scrape=True)
    _write_priced_boards(tmp_path, ["Test Player", "New Player"], dk_over=-160)

    out = io.StringIO()
    monkeypatch.setattr(sys, "stderr", out)
    cli_sink = configure_logging(out)
    try:
        code = run_refresh(data_dir=tmp_path, skip_scrape=True, timing=True, cli_sink=cli_sink)
    finally:
        logger.remove()
        logger.add(sys.__stderr__)

    assert code == 0
    return out.getvalue().splitlines()


_BLOCK_HEADINGS = tuple(
    f"──── {name} ────" for name in ("RUN DIFF", "TIMING", "REFRESH SUMMARY", "RANKED PLAYS", "BOARD")
)


def test_cli_run_prints_blocks_apart_in_order_and_ends_on_the_board(monkeypatch, tmp_path):
    lines = _cli_run_output(monkeypatch, tmp_path)

    at = [lines.index(heading) for heading in _BLOCK_HEADINGS]
    assert lines[0] == "──── RUN ────" and lines[1].startswith("[1/2] ")
    assert at == sorted(at), "\n".join(lines)
    assert all(lines[i - 1] == "" for i in at), "each block opens after one blank line"
    assert lines[-1].startswith("2 rows · ")


_SCRAPE_SECONDS = {"betr": 3.1, "dk": 22.9, "fd": 5.0, "tsb": 8.4}


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_timing_lists_each_source_beside_its_league_dfs_first_in_configured_order(
    mock_preflight, mock_scrape, monkeypatch, tmp_path
):
    clock = [0.0]
    monkeypatch.setattr(time, "perf_counter", lambda: clock[0])

    async def timed_scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        clock[0] += _SCRAPE_SECONDS[source]
        return _ok_result(source, league, 2)

    mock_scrape.side_effect = timed_scrape
    records: list = []
    sink_id = logger.add(lambda message: records.append(message.record), level="INFO")
    try:
        assert run_refresh(data_dir=tmp_path, leagues=("NBA",), timing=True) == 0
    finally:
        logger.remove(sink_id)

    timing = next(r["message"] for r in records if "TIMING" in r["message"]).splitlines()
    scrape = next(line for line in timing if line.lstrip().startswith("scrape NBA"))
    assert scrape.endswith("  Betr  3.1s │ DraftKings 22.9s · FanDuel  5.0s · theScore Bet  8.4s")
    assert [line for line in timing if "Betr  3.1s" in line] == [scrape]


@patch("core.pipeline_runner.scrape_source_league", new_callable=AsyncMock)
@patch("core.pipeline_runner._preflight_betr_auth")
def test_a_running_scrape_shows_which_sources_are_still_out(
    mock_preflight, mock_scrape, monkeypatch, tmp_path
):
    monkeypatch.delenv("LOGURU_LEVEL", raising=False)
    out = _Tty()
    waiting = re.compile(
        r"scrape NBA  . +\d+\.\ds  Betr +\d+\.\ds │ DraftKings     … · FanDuel +\d+\.\ds · theScore Bet +\d+\.\ds"
    )
    seen: list[bool] = []

    async def scrape(source: str, league: str, **_kwargs) -> ScrapeResult:
        if source == "dk":
            deadline = time.monotonic() + 5
            while not waiting.search(out.getvalue()) and time.monotonic() < deadline:
                await asyncio.sleep(0.02)
            seen.append(bool(waiting.search(out.getvalue())))
        return _ok_result(source, league, 2)

    mock_scrape.side_effect = scrape
    monkeypatch.setattr(shutil, "get_terminal_size", lambda: os.terminal_size((200, 24)))
    cli_sink = configure_logging(out)
    try:
        run_refresh(data_dir=tmp_path, leagues=("NBA",), scrape_only=True, cli_sink=cli_sink)
    finally:
        logger.remove()
        logger.add(sys.__stderr__)

    assert re.search(
        r"\r\033\[2K\[1/2\] scrape NBA +\d+\.\ds  "
        r"Betr +\d+\.\ds │ DraftKings +\d+\.\ds · FanDuel +\d+\.\ds · theScore Bet +\d+\.\ds\n",
        out.getvalue(),
    )

    assert seen == [True], out.getvalue()
