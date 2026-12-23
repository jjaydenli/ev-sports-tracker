"""Pipeline artifact paths, wipe rules, and wrapped JSON I/O."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loguru import logger

from config.pipeline_sources import BOOK_SOURCES, DFS_SOURCES, PIPELINE_LEAGUES
from core.ev_run_diff import EV_DIFF_FILENAME, EV_PREVIOUS_FILENAME

SCRAPE_COVERAGE_FILENAME = "scrape_coverage.json"
PIPELINE_RUN_LOCK_FILENAME = ".pipeline_run.lock"
LAST_GOOD_BOARD_DIRNAME = "last_good_board"

EV_OUTPUT_FILENAME = "ev_opportunities.json"
MATCH_REPORT_FILENAME = "match_report.json"
UNMATCHED_BETR_FILENAME = "unmatched_betr.json"
BETR_NORMALIZED = "betr_normalized.json"
DK_NORMALIZED = "dk_normalized.json"
FD_NORMALIZED = "fd_normalized.json"
ESPN_NORMALIZED = "espn_normalized.json"
UNIFIED_OUTPUT_FILENAME = "unified_master_board.json"

MASTER_BOARD_BY_SOURCE: dict[str, str] = {
    "betr": "betr_master_board.json",
    "dk": "dk_master_board.json",
    "fd": "fd_master_board.json",
    "espn": "espn_master_board.json",
}

NORMALIZED_BY_SOURCE: dict[str, str] = {
    "betr": BETR_NORMALIZED,
    "dk": DK_NORMALIZED,
    "fd": FD_NORMALIZED,
    "espn": ESPN_NORMALIZED,
}

EV_ARTIFACTS: tuple[str, ...] = (
    EV_OUTPUT_FILENAME,
    EV_PREVIOUS_FILENAME,
    EV_DIFF_FILENAME,
    MATCH_REPORT_FILENAME,
    UNMATCHED_BETR_FILENAME,
    SCRAPE_COVERAGE_FILENAME,
)

SHARED_ARTIFACTS: tuple[str, ...] = (UNIFIED_OUTPUT_FILENAME,)


def all_pipeline_artifacts() -> tuple[str, ...]:
    """All files owned by a full pipeline run."""
    masters = tuple(MASTER_BOARD_BY_SOURCE.values())
    normalized = tuple(NORMALIZED_BY_SOURCE.values())
    return masters + normalized + SHARED_ARTIFACTS + EV_ARTIFACTS


def artifacts_for_sources(
    dfs_sources: tuple[str, ...],
    book_sources: tuple[str, ...],
    *,
    include_ev: bool,
    include_shared: bool,
) -> list[str]:
    """Files to remove before a partial or full scrape."""
    paths: list[str] = []
    for source in dfs_sources:
        paths.append(MASTER_BOARD_BY_SOURCE[source])
        paths.append(NORMALIZED_BY_SOURCE[source])
    for source in book_sources:
        paths.append(MASTER_BOARD_BY_SOURCE[source])
        paths.append(NORMALIZED_BY_SOURCE[source])
    if include_shared:
        paths.extend(SHARED_ARTIFACTS)
    if include_ev:
        paths.extend(EV_ARTIFACTS)
    return paths


def wipe_files(data_dir: Path, filenames: list[str]) -> None:
    """Delete artifact files if they exist."""
    for name in filenames:
        path = data_dir / name
        if path.exists():
            path.unlink()


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def save_wrapped_board(
    path: Path,
    *,
    run_id: str,
    props: list[dict],
) -> None:
    """Write master or normalized board with run metadata (atomic replace)."""
    payload = {
        "run_id": run_id,
        "generated_at": utc_now_iso(),
        "props": props,
    }
    _atomic_write_json(Path(path), payload, indent=4)


def _atomic_write_json(path: Path, payload: dict[str, Any], *, indent: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with tmp_path.open("w", encoding="utf-8") as file:
            json.dump(payload, file, indent=indent)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@contextmanager
def pipeline_run_lock(data_dir: Path) -> Iterator[None]:
    """Exclusive lock so only one ``./ev`` mutates ``data/processed`` at a time.

    Overlapping writers race wipe/persist/load and raise ``run_id`` mismatches.
    Callers block until the prior run releases the lock.
    """
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    lock_path = data_dir / PIPELINE_RUN_LOCK_FILENAME
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            logger.warning(
                "another ./ev holds the processed-dir lock; waiting..."
            )
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def save_last_good_board(data_dir: Path) -> None:
    """Copy a run's coverage and EV board into ``last_good_board/``.

    ``./ev`` calls this for every completed scrape run, empty ones too, before it
    releases the lock. The next ``./ev`` wipes both files as soon as it takes the lock,
    and ``./loop`` starts it at once, so the copy is the only place the local board can
    read each run's board. Each file lands whole (copy, then rename) because the local
    board reads it mid-run.
    """
    data_dir = Path(data_dir)
    saved_dir = data_dir / LAST_GOOD_BOARD_DIRNAME
    saved_dir.mkdir(exist_ok=True)
    for name in (SCRAPE_COVERAGE_FILENAME, EV_OUTPUT_FILENAME):
        partial = saved_dir / f"{name}.partial"
        shutil.copyfile(data_dir / name, partial)
        os.replace(partial, saved_dir / name)


def pipeline_run_in_progress(data_dir: Path) -> bool:
    """True while some ``./ev`` holds :func:`pipeline_run_lock` on ``data_dir``.

    Probes with a shared, non-blocking ``flock`` and releases it at once: a held
    exclusive lock refuses it, while concurrent probes never refuse each other.
    """
    lock_path = Path(data_dir) / PIPELINE_RUN_LOCK_FILENAME
    if not lock_path.exists():
        return False
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    return False


def load_wrapped_board(path: Path) -> tuple[str | None, list[dict]]:
    """
    Load props from a board file.

    Supports wrapped ``{run_id, props}`` and legacy bare lists.
    """
    if not path.exists():
        return None, []

    with path.open(encoding="utf-8") as file:
        data = json.load(file)

    if isinstance(data, list):
        return None, data
    if isinstance(data, dict):
        props = data.get("props")
        if isinstance(props, list):
            run_id = data.get("run_id")
            return (str(run_id) if run_id else None), props
    return None, []


def assert_run_id(path: Path, expected_run_id: str, *, label: str) -> list[dict]:
    """Load props and fail if run_id does not match (fresh-only runs)."""
    run_id, props = load_wrapped_board(path)
    if run_id != expected_run_id:
        raise ValueError(
            f"{label} run_id mismatch: file has {run_id!r}, expected {expected_run_id!r}"
        )
    return props


def write_scrape_coverage(
    path: Path,
    *,
    run_id: str,
    mode: str,
    dfs_sources: tuple[str, ...],
    book_sources: tuple[str, ...],
    leagues: tuple[str, ...],
    sources: dict[str, dict[str, Any]],
    ev_eligible: bool,
    previous_run_id: str | None = None,
) -> None:
    """Persist scrape coverage and run metadata."""
    payload = {
        "run_id": run_id,
        "generated_at": utc_now_iso(),
        "mode": mode,
        "dfs": list(dfs_sources),
        "books": list(book_sources),
        "leagues": list(leagues),
        "sources": sources,
        "ev": {
            "eligible": ev_eligible,
            "previous_run_id": previous_run_id,
        },
    }
    _atomic_write_json(path, payload, indent=2)


def _coverage_source_part(source: str, entry: dict) -> str:
    status = entry.get("status")
    if status == "ok":
        part = f"{source} {entry.get('prop_count', 0):,}"
    elif status == "no_events":
        part = f"{source} no games"
    else:
        part = f"{source} {status}"
    if entry.get("blocked_requests"):
        part += f" (blocked {entry['blocked_requests']}/{entry['requests']})"
    return part


def _entries_by_league(sources: dict[str, dict]) -> dict[str, list[tuple[str, dict]]]:
    by_league: dict[str, list[tuple[str, dict]]] = {}
    for key, entry in sources.items():
        source, league = key.split(":", 1)
        by_league.setdefault(league, []).append((source, entry))
    return by_league


def format_coverage_summary(sources: dict[str, dict]) -> str:
    """Raw rows per source, grouped by league; leagues with no games collapse to one part."""
    parts: list[str] = []
    no_games: list[str] = []
    for league, entries in _entries_by_league(sources).items():
        if all(entry.get("status") in ("no_events", "skipped") for _, entry in entries):
            no_games.append(league)
            continue
        sources_part = " · ".join(_coverage_source_part(s, e) for s, e in entries)
        parts.append(f"{league} raw rows: {sources_part}")
    if no_games:
        parts.append(f"{', '.join(no_games)} no games")
    return " · ".join(parts)


def failed_sources(
    sources: dict[str, dict], source_names: tuple[str, ...] | list[str]
) -> list[str]:
    """Sorted coverage keys whose source is in ``source_names`` and whose status is failed."""
    return sorted(
        key
        for key, entry in sources.items()
        if key.split(":", 1)[0] in source_names and entry.get("status") == "failed"
    )


def failures_missing_from_board(
    sources: dict[str, dict],
    dfs_sources: tuple[str, ...] | list[str],
    book_sources: tuple[str, ...] | list[str],
) -> list[str]:
    """The failed coverage keys that cost the board prices: every DFS failure, and a book's
    only where a DFS source has props to price."""
    missing: list[str] = []
    for league, entries in _entries_by_league(sources).items():
        dfs_has_props = any(
            source in dfs_sources and entry.get("status") == "ok" for source, entry in entries
        )
        counted = [*dfs_sources, *(book_sources if dfs_has_props else ())]
        missing += failed_sources(
            {f"{source}:{league}": entry for source, entry in entries}, counted
        )
    return missing


def unscraped_leagues(
    sources: dict[str, dict],
    dfs_sources: tuple[str, ...] | list[str],
    book_sources: tuple[str, ...] | list[str],
) -> list[str]:
    """Sorted leagues this run could not scrape.

    A league is unscraped when a DFS source failed in it, or a DFS source has props in it
    and every book that ran there (not ``skipped``, at least one) failed.
    """
    unscraped = []
    for league, entries in _entries_by_league(sources).items():
        dfs = [entry.get("status") for source, entry in entries if source in dfs_sources]
        books_ran = [
            entry.get("status")
            for source, entry in entries
            if source in book_sources and entry.get("status") != "skipped"
        ]
        if "failed" in dfs or (
            "ok" in dfs and books_ran and all(status == "failed" for status in books_ran)
        ):
            unscraped.append(league)
    return sorted(unscraped)


def default_full_run_sources() -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Default dfs, books, and leagues for a full ``./ev`` run."""
    return DFS_SOURCES, BOOK_SOURCES, PIPELINE_LEAGUES
