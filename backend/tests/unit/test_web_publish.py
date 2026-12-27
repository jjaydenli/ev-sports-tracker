"""Scrape-job publisher: which runs carry a board, what reaches the public log, retries.

Oracle: the Decision 4 rule (board only when exit 0, same ``run_id``, at least one row)
and the publisher contract in the live-web-board design. Data dirs are written with the
pipeline's own ``write_scrape_coverage``/``save_wrapped_board``; HTTP goes through
``httpx.MockTransport``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from core.pipeline_artifacts import (
    PRICED_BOARD_FILENAME,
    SCRAPE_COVERAGE_FILENAME,
    save_wrapped_board,
    write_scrape_coverage,
)
from web.models import RunPayload
from web.publish import (
    MAX_PUBLISHED_ROWS,
    POST_TIMEOUT_S,
    RETRY_DELAY_S,
    build_run_payload,
    main,
)

API_URL = "https://board.test"
PUSH_TOKEN = "push-token"

_HEALTHY_SOURCES = {
    "betr:NBA": {"source": "betr", "league": "NBA", "status": "ok", "prop_count": 243},
    "dk:NBA": {"source": "dk", "league": "NBA", "status": "ok", "prop_count": 365,
               "requests": 40, "blocked_requests": 0},
    "fd:NBA": {"source": "fd", "league": "NBA", "status": "ok", "prop_count": 236},
}
_PARTIAL_DK_BLOCK = {
    **_HEALTHY_SOURCES,
    "dk:NBA": {**_HEALTHY_SOURCES["dk:NBA"], "prop_count": 70, "blocked_requests": 3},
}
_FULL_DK_BLOCK = {
    **_HEALTHY_SOURCES,
    "dk:NBA": {"source": "dk", "league": "NBA", "status": "failed", "reason": "blocked",
               "prop_count": 0, "requests": 40, "blocked_requests": 40},
}
_AUTH_FAILURE = {
    "betr:NBA": {"source": "betr", "league": "NBA", "status": "failed", "reason": "auth",
                 "error": "Offline user session not found", "prop_count": 0},
}


def _write_coverage(data_dir: Path, run_id: str, sources: dict[str, dict]) -> None:
    write_scrape_coverage(
        data_dir / SCRAPE_COVERAGE_FILENAME,
        run_id=run_id,
        mode="full",
        dfs_sources=("betr",),
        book_sources=("dk", "fd"),
        leagues=("NBA",),
        sources=sources,
        ev_eligible=True,
    )


def _write_board(data_dir: Path, run_id: str, rows: list[dict]) -> None:
    save_wrapped_board(data_dir / PRICED_BOARD_FILENAME, run_id=run_id, props=rows)


# (id, exit_code, coverage (run_id, sources) or None, board (run_id, has_rows) or None,
#  expected outcome). The board is attached exactly when the outcome is "ok".
_CASES = [
    # --scrape-only exits 0 and does not wipe or rewrite the EV board.
    ("exit-0-board-from-older-run", 0, ("run-2", _HEALTHY_SOURCES), ("run-1", True), "failed"),
    ("exit-0-no-board-file", 0, ("run-2", _HEALTHY_SOURCES), None, "failed"),
    ("crash-after-board-written", 1, ("run-2", _HEALTHY_SOURCES), ("run-2", True), "failed"),
    ("no-props-posted-yet", 0, ("run-2", _HEALTHY_SOURCES), ("run-2", False), "empty"),
    ("zero-rows-on-failed-run", 1, ("run-2", _HEALTHY_SOURCES), ("run-2", False), "failed"),
]


@pytest.mark.parametrize(
    ("exit_code", "coverage", "board", "expected_outcome"),
    [case[1:] for case in _CASES],
    ids=[case[0] for case in _CASES],
)
def test_board_attached_only_for_a_clean_run_with_rows(
    tmp_path: Path,
    s1_ev_rows: list[dict],
    exit_code: int,
    coverage: tuple[str, dict[str, dict]],
    board: tuple[str, bool] | None,
    expected_outcome: str,
) -> None:
    coverage_run_id, sources = coverage
    _write_coverage(tmp_path, coverage_run_id, sources)
    if board is not None:
        board_run_id, has_rows = board
        _write_board(tmp_path, board_run_id, s1_ev_rows if has_rows else [])

    payload = build_run_payload(tmp_path, exit_code)

    assert payload["run_id"] == coverage_run_id
    assert payload["exit_code"] == exit_code
    assert payload["outcome"] == expected_outcome
    assert payload["coverage"] == json.loads((tmp_path / SCRAPE_COVERAGE_FILENAME).read_text())
    if expected_outcome == "ok":
        assert payload["board"] == {"run_id": coverage_run_id, "props": s1_ev_rows}
    else:
        assert payload["board"] is None
    RunPayload.model_validate(payload)


def test_missing_coverage_is_a_failed_run_with_empty_health(
    tmp_path: Path, s1_ev_rows: list[dict]
) -> None:
    """A crash before coverage is written; a leftover board must still not be attached."""
    _write_board(tmp_path, "run-1", s1_ev_rows)

    payload = build_run_payload(tmp_path, 0)

    assert payload["run_id"].startswith("nocoverage-")
    assert payload["outcome"] == "failed"
    assert payload["coverage"] == {}
    assert payload["board"] is None
    RunPayload.model_validate(payload)


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


_CLOCK = _FakeClock()


@pytest.fixture
def push_env(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    monkeypatch.setenv("BOARD_API_URL", API_URL)
    monkeypatch.setenv("BOARD_PUSH_TOKEN", PUSH_TOKEN)
    sleeps: list[float] = []
    monkeypatch.setattr("web.publish.time.sleep", sleeps.append)
    _CLOCK.now = 0.0
    monkeypatch.setattr("web.publish.time.monotonic", _CLOCK)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return sleeps


def _healthy_dir(data_dir: Path, rows: list[dict]) -> Path:
    _write_coverage(data_dir, "run-2", _HEALTHY_SOURCES)
    _write_board(data_dir, "run-2", rows)
    return data_dir


def _argv(data_dir: Path, exit_code: int = 0) -> list[str]:
    return ["--exit-code", str(exit_code), "--data-dir", str(data_dir)]


def _transport(responses: list[Callable[[httpx.Request], httpx.Response]]) -> tuple[
    httpx.MockTransport, list[httpx.Request]
]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return responses[len(seen) - 1](request)

    return httpx.MockTransport(handler), seen


def _status(code: int) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(code, json={"run_id": "run-2", "outcome": "ok"})


def _connect_error(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


def _after(
    seconds: float, reply: Callable[[httpx.Request], httpx.Response]
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        _CLOCK.now += seconds
        return reply(request)

    return handler


def _render_edge_503(request: httpx.Request) -> httpx.Response:
    return httpx.Response(503, text="Service Unavailable")


def _starlette_500(request: httpx.Request) -> httpx.Response:
    return httpx.Response(500, text="Internal Server Error")


def _bad_token(request: httpx.Request) -> httpx.Response:
    return httpx.Response(401, json={"detail": "invalid push token"})


def test_main_posts_the_run_and_logs_no_prop(
    tmp_path: Path,
    s1_ev_rows: list[dict],
    push_env: list[float],
    capsys: pytest.CaptureFixture[str],
) -> None:
    data_dir = _healthy_dir(tmp_path, s1_ev_rows)
    transport, seen = _transport([_status(200)])

    assert main(_argv(data_dir), transport=transport) == 0

    (request,) = seen
    assert request.method == "POST"
    assert str(request.url) == f"{API_URL}/api/runs"
    assert request.headers["Authorization"] == f"Bearer {PUSH_TOKEN}"
    sent = RunPayload.model_validate_json(request.content)
    assert sent.outcome == "ok"
    assert sent.board is not None and sent.board.props == s1_ev_rows

    out = capsys.readouterr()
    lines = out.out.strip().splitlines()
    assert len(lines) == 1
    players = {row["player"] for row in s1_ev_rows}
    assert players
    for player in players:
        assert player not in out.out
        assert player not in out.err


@pytest.mark.parametrize(
    ("row_count", "expected_dropped"),
    [(MAX_PUBLISHED_ROWS, 0), (MAX_PUBLISHED_ROWS + 1, 1)],
    ids=["at-ceiling", "one-over-ceiling"],
)
def test_main_caps_the_published_board_at_max_rows(
    tmp_path: Path,
    push_env: list[float],
    capsys: pytest.CaptureFixture[str],
    row_count: int,
    expected_dropped: int,
) -> None:
    # Rows are opaque to web/; only their order matters here (the engine ranks by EV).
    rows = [{"rank": i} for i in range(row_count)]
    transport, seen = _transport([_status(200)])

    assert main(_argv(_healthy_dir(tmp_path, rows)), transport=transport) == 0

    sent = RunPayload.model_validate_json(seen[0].content)
    assert sent.outcome == "ok"
    assert sent.board is not None and sent.board.props == rows[:MAX_PUBLISHED_ROWS]
    line = capsys.readouterr().out.strip()
    if expected_dropped:
        assert line.endswith(f"· {expected_dropped} row over the cap dropped")
    else:
        assert "over the cap" not in line


@pytest.mark.parametrize(
    ("responses", "expected_exit", "expected_requests"),
    [
        ([_status(503), _status(200)], 0, 2),
        ([_connect_error, _status(200)], 0, 2),
    ],
    ids=["5xx-then-ok", "connect-error-then-ok"],
)
def test_main_retries_once_on_cold_start(
    tmp_path: Path,
    s1_ev_rows: list[dict],
    push_env: list[float],
    responses: list[Callable[[httpx.Request], httpx.Response]],
    expected_exit: int,
    expected_requests: int,
) -> None:
    transport, seen = _transport(responses)

    assert main(_argv(_healthy_dir(tmp_path, s1_ev_rows)), transport=transport) == expected_exit
    assert len(seen) == expected_requests
    assert push_env == [RETRY_DELAY_S] * (expected_requests - 1)


@pytest.mark.parametrize(
    ("responses", "expected"),
    [
        (
            [_after(0.4, _render_edge_503), _after(0.3, _render_edge_503)],
            "board not published: HTTP 503 from Render, API not reached (0.4 s, 0.3 s), "
            "previous rows kept",
        ),
        (
            [_after(1.2, _starlette_500), _after(1.1, _starlette_500)],
            "board not published: HTTP 500 from the API: unhandled error, see Render logs "
            "(1.2 s, 1.1 s), previous rows kept",
        ),
        (
            [_after(0.8, _bad_token)],
            "board not published: HTTP 401 from the API: invalid push token (0.8 s), "
            "previous rows kept",
        ),
        (
            [_after(0.2, _connect_error), _after(0.3, _render_edge_503)],
            "board not published: HTTP 503 from Render, API not reached (0.2 s, 0.3 s), "
            "previous rows kept",
        ),
    ],
    ids=["render-edge-503", "api-unhandled-500", "api-string-detail", "connect-error-then-503"],
)
def test_failed_publish_names_who_refused_and_how_fast(
    tmp_path: Path,
    s1_ev_rows: list[dict],
    push_env: list[float],
    capsys: pytest.CaptureFixture[str],
    responses: list[Callable[[httpx.Request], httpx.Response]],
    expected: str,
) -> None:
    transport, _ = _transport(responses)

    assert main(_argv(_healthy_dir(tmp_path, s1_ev_rows)), transport=transport) == 1

    assert capsys.readouterr().out.startswith(expected + " · ")


def test_failed_publish_counts_validation_issues_and_never_echoes_their_input(
    tmp_path: Path,
    s1_ev_rows: list[dict],
    push_env: list[float],
    capsys: pytest.CaptureFixture[str],
) -> None:
    player = s1_ev_rows[0]["player"]
    issue = {"type": "missing", "loc": ["body", "board", "props", 0], "msg": "Field required"}
    detail = [{**issue, "input": {"player": player}}, {**issue, "input": player}]
    transport, _ = _transport(
        [_after(0.9, lambda request: httpx.Response(422, json={"detail": detail}))]
    )

    assert main(_argv(_healthy_dir(tmp_path, s1_ev_rows)), transport=transport) == 1

    out = capsys.readouterr().out
    assert out.startswith(
        "board not published: HTTP 422 from the API: validation error (2 issues) (0.9 s), "
        "previous rows kept · "
    )
    assert player not in out


@pytest.mark.parametrize("missing", ["BOARD_API_URL", "BOARD_PUSH_TOKEN"])
def test_main_without_api_env_fails_without_posting(
    tmp_path: Path,
    s1_ev_rows: list[dict],
    push_env: list[float],
    monkeypatch: pytest.MonkeyPatch,
    missing: str,
) -> None:
    monkeypatch.delenv(missing)
    transport, seen = _transport([_status(200)])

    assert main(_argv(_healthy_dir(tmp_path, s1_ev_rows)), transport=transport) == 1
    assert seen == []


_OFF_SEASON = {
    **_HEALTHY_SOURCES,
    "dk:MLB": {"source": "dk", "league": "MLB", "status": "no_events", "prop_count": 0,
               "requests": 1, "blocked_requests": 0},
    "fd:WNBA": {"source": "fd", "league": "WNBA", "status": "skipped", "prop_count": 0},
}
_FD_FAILED_NO_REASON = {
    **_HEALTHY_SOURCES,
    "fd:NBA": {"source": "fd", "league": "NBA", "status": "failed", "prop_count": 0},
}


@pytest.mark.parametrize(
    ("sources", "expected_failed"),
    [
        (_PARTIAL_DK_BLOCK, []),
        (_OFF_SEASON, []),
        (_FD_FAILED_NO_REASON, ["fd:NBA"]),
        ({**_HEALTHY_SOURCES, **_AUTH_FAILURE}, ["betr:NBA"]),
    ],
    ids=["partial-dk-block", "off-season", "fd-failed-no-reason", "betr-alone-failed"],
)
def test_main_fails_the_run_after_posting_when_a_source_failed(
    tmp_path: Path,
    s1_ev_rows: list[dict],
    push_env: list[float],
    monkeypatch: pytest.MonkeyPatch,
    sources: dict[str, dict],
    expected_failed: list[str],
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    _write_coverage(tmp_path, "run-2", sources)
    _write_board(tmp_path, "run-2", s1_ev_rows)
    transport, seen = _transport([_status(200)])

    exit_code = main(_argv(tmp_path), transport=transport)

    assert exit_code == (1 if expected_failed else 0)
    (request,) = seen
    sent = RunPayload.model_validate_json(request.content)
    assert sent.outcome == "ok"
    assert sent.board is not None and sent.board.props == s1_ev_rows
    table_rows = [line for line in summary.read_text().splitlines() if line.startswith("| ")]
    named = [":".join(row.split(" | ")[:2])[2:] for row in table_rows[2:]]
    assert named == expected_failed


def test_publish_line_shows_rows_blocks_and_failures_and_collapses_empty_leagues(
    tmp_path: Path,
    s1_ev_rows: list[dict],
    push_env: list[float],
    capsys: pytest.CaptureFixture[str],
) -> None:
    sources = {
        **_OFF_SEASON,
        "dk:NBA": {**_PARTIAL_DK_BLOCK["dk:NBA"], "prop_count": 2230},
        "fd:NBA": _FD_FAILED_NO_REASON["fd:NBA"],
    }
    _write_coverage(tmp_path, "run-2", sources)
    _write_board(tmp_path, "run-2", _THREE_ROWS)

    assert main(_argv(tmp_path), transport=_transport([_status(200)])[0]) == 1

    assert capsys.readouterr().out == (
        "board updated: 3 rows, 1 source missing · "
        "NBA raw rows: betr 243 · dk 2,230 (blocked 3/40) · fd failed · MLB, WNBA no games\n"
    )


_THREE_ROWS = [{"rank": i} for i in range(3)]
_NO_DFS_PROPS = {
    **_HEALTHY_SOURCES,
    "betr:NBA": {"source": "betr", "league": "NBA", "status": "no_events", "prop_count": 0},
}


def _read_timeout(request: httpx.Request) -> httpx.Response:
    _CLOCK.now += POST_TIMEOUT_S
    raise httpx.ReadTimeout("no answer", request=request)


_VERDICT_CASES = [
    (
        "source-failed",
        {**_FULL_DK_BLOCK, "betr:WNBA": {**_AUTH_FAILURE["betr:NBA"], "league": "WNBA"}},
        _THREE_ROWS,
        [_status(200)],
        1,
        "### board updated: 3 rows, 2 sources missing\n\n"
        "| source | league | error |\n| --- | --- | --- |\n"
        "| betr | WNBA | Offline user session not found |\n"
        "| dk | NBA | blocked |\n",
    ),
    (
        "book-failed-where-betr-has-no-props",
        {
            **_HEALTHY_SOURCES,
            "betr:MLB": {"source": "betr", "league": "MLB", "status": "no_events", "prop_count": 0},
            "dk:MLB": {"source": "dk", "league": "MLB", "status": "failed", "prop_count": 0,
                       "error": "1/1 requests failed (500)"},
            "fd:MLB": {"source": "fd", "league": "MLB", "status": "ok", "prop_count": 12},
        },
        _THREE_ROWS,
        [_status(200)],
        0,
        "### board updated: 3 rows, 1 source missing\n\n"
        "| source | league | error |\n| --- | --- | --- |\n"
        "| dk | MLB | 1/1 requests failed (500) |\n",
    ),
    (
        "market-missing",
        {
            **_HEALTHY_SOURCES,
            "espn:NBA": {
                "source": "espn", "league": "NBA", "status": "ok", "prop_count": 1989,
                "missing_markets": ["Assists milestones", "Points(O/U)"],
            },
        },
        _THREE_ROWS,
        [_status(200)],
        0,
        "### board updated: 3 rows\n\n"
        "espn NBA has no pregame odds for: Assists milestones, Points(O/U)\n",
    ),
    ("no-dfs-props", _NO_DFS_PROPS, [], [_status(200)], 0, "### board updated: 0 rows\n"),
    (
        "post-timed-out",
        _HEALTHY_SOURCES,
        _THREE_ROWS,
        [_read_timeout, _read_timeout],
        1,
        f"### board not published: ReadTimeout ({POST_TIMEOUT_S:.1f} s, {POST_TIMEOUT_S:.1f} s), "
        "previous rows kept\n",
    ),
    ("no-coverage", None, None, [_status(200)], 0, "### board stale: previous rows kept\n"),
]


@pytest.mark.parametrize(
    ("sources", "rows", "responses", "expected_exit", "expected_summary"),
    [case[1:] for case in _VERDICT_CASES],
    ids=[case[0] for case in _VERDICT_CASES],
)
def test_step_summary_states_the_verdict_and_names_failed_sources(
    tmp_path: Path,
    push_env: list[float],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    sources: dict[str, dict] | None,
    rows: list[dict] | None,
    responses: list[Callable[[httpx.Request], httpx.Response]],
    expected_exit: int,
    expected_summary: str,
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    if sources is not None:
        _write_coverage(tmp_path, "run-2", sources)
    if rows is not None:
        _write_board(tmp_path, "run-2", rows)

    assert main(_argv(tmp_path), transport=_transport(responses)[0]) == expected_exit

    assert summary.read_text() == expected_summary
    verdict = expected_summary.splitlines()[0].removeprefix("### ")
    assert capsys.readouterr().out.startswith(verdict)
