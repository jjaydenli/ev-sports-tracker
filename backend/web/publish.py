"""Post one scrape run's health, and its board when the run produced one, to the board API.

Run by the scheduled workflow after ``./ev``, from ``backend``::

    python -m web.publish --exit-code "$EV_EXIT_CODE"

Env: ``BOARD_API_URL``, ``BOARD_PUSH_TOKEN``. Workflow logs are public, so this prints
one line (verdict, then raw rows per source) and never a prop. When
``GITHUB_STEP_SUMMARY`` is set, it also appends the verdict, a failed-sources table and
any missing markets to the run's summary.

Exits 1 when the POST fails, or after a successful POST when a DFS source failed, or a
book failed in a league where a DFS source has props, so the workflow run goes red and
GitHub emails the owner. Every failed source is in the summary either way.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from core.pipeline_artifacts import (
    PRICED_BOARD_FILENAME,
    SCRAPE_COVERAGE_FILENAME,
    failed_sources,
    failures_missing_from_board,
    format_coverage_summary,
    load_wrapped_board,
    utc_now_iso,
)
from core.pipeline_runner import DEFAULT_DATA_DIR

# Render's free web service takes about a minute to wake from sleep.
POST_TIMEOUT_S = 150.0
RETRY_DELAY_S = 10.0
# ``./ev --top-n all`` is uncapped, so the bound on what one POST carries sits here: about
# 5x the largest board seen (~1.2 KB a row). Capped here, not rejected by the API, so an
# oversized board never costs the run its health record.
MAX_PUBLISHED_ROWS = 2000
# external: https://github.com/encode/starlette/blob/master/starlette/middleware/errors.py
STARLETTE_UNHANDLED_500_BODY = "Internal Server Error"


def build_run_payload(data_dir: Path, exit_code: int) -> dict[str, Any]:
    """Run envelope for ``POST /api/runs``.

    A run is ``ok`` (board attached) when ``./ev`` exited 0, the board's ``run_id`` is
    this run's, and it has at least one row; ``empty`` when the same holds with zero rows
    (no board attached, yet it replaces the shown board); anything else is ``failed``,
    health only, so the site keeps the previous board.
    """
    coverage_path = data_dir / SCRAPE_COVERAGE_FILENAME
    if not coverage_path.exists():
        now = utc_now_iso()
        return {
            "run_id": f"nocoverage-{now}",
            "generated_at": now,
            "exit_code": exit_code,
            "outcome": "failed",
            "coverage": {},
            "board": None,
        }

    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    run_id = str(coverage["run_id"])
    board_run_id, props = load_wrapped_board(data_dir / PRICED_BOARD_FILENAME)
    clean_run = exit_code == 0 and board_run_id == run_id

    board = None
    if clean_run and props:
        outcome = "ok"
        board = {"run_id": run_id, "props": props}
    elif clean_run:
        outcome = "empty"
    else:
        outcome = "failed"

    return {
        "run_id": run_id,
        "generated_at": coverage.get("generated_at") or utc_now_iso(),
        "exit_code": exit_code,
        "outcome": outcome,
        "coverage": coverage,
        "board": board,
    }


def cap_board_rows(payload: dict[str, Any], max_rows: int = MAX_PUBLISHED_ROWS) -> int:
    """Keep the board's first ``max_rows`` rows (already ranked by EV); return how many
    were dropped."""
    board = payload.get("board")
    if not board:
        return 0
    props = board["props"]
    dropped = max(len(props) - max_rows, 0)
    board["props"] = props[:max_rows]
    return dropped


def post_run(
    payload: dict[str, Any],
    *,
    api_url: str,
    token: str,
    transport: httpx.BaseTransport | None = None,
) -> str | None:
    """POST the run, retrying once on a connection error or 5xx.

    Returns ``None`` on a 2xx, else the last attempt's cause (who refused the POST, and
    the API's reason when it sent one) and every attempt's seconds. No payload content.
    """
    url = f"{api_url.rstrip('/')}/api/runs"
    headers = {"Authorization": f"Bearer {token}"}
    cause = ""
    seconds: list[float] = []
    with httpx.Client(transport=transport, timeout=POST_TIMEOUT_S) as client:
        for attempt in range(2):
            if attempt:
                time.sleep(RETRY_DELAY_S)
            started = time.monotonic()
            try:
                response = client.post(url, json=payload, headers=headers)
            except httpx.TransportError as exc:
                seconds.append(time.monotonic() - started)
                cause = type(exc).__name__
                continue
            seconds.append(time.monotonic() - started)
            if response.is_success:
                return None
            cause = _describe_refusal(response)
            if not response.is_server_error:
                break
    timings = ", ".join(f"{s:.1f} s" for s in seconds)
    return f"{cause} ({timings})"


def _describe_refusal(response: httpx.Response) -> str:
    status = f"HTTP {response.status_code}"
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and "detail" in body:
        detail = body["detail"]
        if isinstance(detail, str):
            return f"{status} from the API: {detail}"
        issues = len(detail) if isinstance(detail, list) else 1
        return f"{status} from the API: validation error ({_count(issues, 'issue')})"
    if response.status_code == 500 and response.text == STARLETTE_UNHANDLED_500_BODY:
        return f"{status} from the API: unhandled error, see Render logs"
    return f"{status} from Render, API not reached"


def _count(n: int, unit: str) -> str:
    return f"{n:,} {unit}" + ("" if n == 1 else "s")


def run_verdict(payload: dict[str, Any], *, failure: str | None, failed: list[str]) -> str:
    """What the site shows after this run: updated, stale, or not published."""
    if failure is not None:
        return f"board not published: {failure}, previous rows kept"
    if payload["outcome"] == "failed":
        return "board stale: previous rows kept"
    board = payload.get("board")
    verdict = f"board updated: {_count(len(board['props']) if board else 0, 'row')}"
    if failed:
        verdict += f", {_count(len(failed), 'source')} missing"
    return verdict


def format_step_summary(verdict: str, sources: dict[str, dict], failed: list[str]) -> str:
    """Markdown for ``GITHUB_STEP_SUMMARY``: verdict, failed sources, then missing markets."""
    text = f"### {verdict}\n"
    if failed:
        text += "\n| source | league | error |\n| --- | --- | --- |\n"
        for key in failed:
            source, league = key.split(":", 1)
            entry = sources[key]
            error = entry.get("error") or entry.get("reason") or "no error recorded"
            text += f"| {source} | {league} | {error} |\n"
    for key, entry in sorted(sources.items()):
        if entry.get("missing_markets"):
            markets = ", ".join(entry["missing_markets"])
            text += f"\n{key.replace(':', ' ')} has no pregame odds for: {markets}\n"
    return text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m web.publish",
        description="Publish the latest ./ev run to the board API.",
    )
    parser.add_argument("--exit-code", type=int, required=True, help="./ev exit code")
    parser.add_argument("--data-dir", type=Path, default=Path(DEFAULT_DATA_DIR))
    return parser


def main(
    argv: list[str] | None = None, *, transport: httpx.BaseTransport | None = None
) -> int:
    args = build_parser().parse_args(argv)
    api_url = os.getenv("BOARD_API_URL")
    token = os.getenv("BOARD_PUSH_TOKEN")
    if not api_url or not token:
        print("publish: BOARD_API_URL and BOARD_PUSH_TOKEN must be set", file=sys.stderr)
        return 1

    payload = build_run_payload(args.data_dir, args.exit_code)
    dropped = cap_board_rows(payload)
    failure = post_run(payload, api_url=api_url, token=token, transport=transport)
    coverage = payload["coverage"]
    sources = coverage.get("sources") or {}
    dfs_sources = coverage.get("dfs") or []
    book_sources = coverage.get("books") or []
    failed = failed_sources(sources, [*dfs_sources, *book_sources])
    verdict = run_verdict(payload, failure=failure, failed=failed)
    parts = [verdict, format_coverage_summary(sources)]
    if dropped:
        parts.append(f"{_count(dropped, 'row')} over the cap dropped")
    print(" · ".join(part for part in parts if part))

    step_summary = os.getenv("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as handle:
            handle.write(format_step_summary(verdict, sources, failed))
    if failure is not None or failures_missing_from_board(
        sources, dfs_sources, book_sources
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
