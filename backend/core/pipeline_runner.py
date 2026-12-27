"""End-to-end refresh: scrape all leagues → normalize → EV scan."""

from __future__ import annotations

import argparse
import asyncio
import itertools
import os
import shutil
import signal
import sys
import threading
import time
import uuid
import warnings
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from loguru import logger

from config.pipeline_sources import (
    BOOK_SOURCES,
    DFS_SOURCES,
    PIPELINE_LEAGUES,
    SOURCE_LABELS,
    parse_csv_sources,
    parse_leagues,
)
from core.ev_display import format_columns, format_ranked_plays
from core.ev_pipeline import (
    EvScan,
    load_comparison_inputs,
    persist_match_diagnostics,
    run_ev_scan,
)
from core.ev_run_diff import build_opportunity_row_id, format_run_diff_summary
from core.pipeline_artifacts import (
    BETR_NORMALIZED,
    DK_NORMALIZED,
    PRICED_BOARD_FILENAME,
    SCRAPE_COVERAGE_FILENAME,
    all_pipeline_artifacts,
    artifacts_for_sources,
    failed_sources,
    format_coverage_summary,
    load_wrapped_board,
    pipeline_run_lock,
    save_last_good_board,
    save_wrapped_board,
    unscraped_leagues,
    wipe_files,
    write_scrape_coverage,
)
from core.pipeline_scrape import scrape_source_league
from core.pipeline_timing import PipelineTimer, bar, format_source_times
from core.scrape_result import ScrapeResult
from parsers.normalize import (
    normalize_all,
    persist_source_boards,
    persist_unified_board,
)
from scrapers.dfs.betr.betr_auth import (
    BetrAuthError,
    ensure_betr_token,
    validate_betr_token_or_raise,
)

if TYPE_CHECKING:
    from loguru import Record

DEFAULT_DATA_DIR = "data/processed"


class _HelpFormatter(
    argparse.ArgumentDefaultsHelpFormatter,
    argparse.RawDescriptionHelpFormatter,
):
    """Show meaningful defaults; preserve epilog line breaks."""

    def _get_help_string(self, action: argparse.Action) -> str:
        help_text = action.help or ""
        if action.default in (None, False, argparse.SUPPRESS):
            return help_text
        return f"{help_text} (default: {action.default})"


def _backend_root() -> Path:
    return Path(__file__).resolve().parent.parent


BETR_AUTH_FIX_HINT = (
    "fix: re-capture BETR_REFRESH_TOKEN per docs/betting_odds/betr.md "
    "(Re-capturing a dead refresh token); the previous board was kept"
)


def _preflight_betr_auth(*, skip_expiry_check: bool) -> None:
    """Validate or obtain a Betr token before scraping; raises BetrAuthError."""
    if skip_expiry_check:
        return
    validate_betr_token_or_raise(asyncio.run(ensure_betr_token()))


def _betr_auth_failure_coverage(
    leagues: tuple[str, ...], error: str
) -> dict[str, dict]:
    """Coverage entries for a run stopped by Betr auth, so the failure reason is on disk."""
    return {
        result.coverage_key: result.to_dict()
        for result in (
            ScrapeResult(
                source="betr", league=league, status="failed", error=error, reason="auth"
            )
            for league in leagues
        )
    }


def _resolve_run_scope(
    *,
    dfs: tuple[str, ...] | None,
    books: tuple[str, ...] | None,
    leagues: tuple[str, ...] | None,
    scrape_only: bool,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Resolve dfs, books, and leagues for this invocation."""
    if scrape_only:
        resolved_dfs = dfs if dfs is not None else DFS_SOURCES
        resolved_books = books if books is not None else BOOK_SOURCES
    else:
        resolved_dfs = DFS_SOURCES
        resolved_books = books if books is not None else BOOK_SOURCES
    resolved_leagues = leagues if leagues is not None else PIPELINE_LEAGUES
    return resolved_dfs, resolved_books, resolved_leagues


def _is_full_run(
    dfs_sources: tuple[str, ...],
    book_sources: tuple[str, ...],
    leagues: tuple[str, ...],
) -> bool:
    return (
        dfs_sources == DFS_SOURCES
        and book_sources == BOOK_SOURCES
        and leagues == PIPELINE_LEAGUES
    )


async def _scrape_league_sources(
    league: str,
    dfs_sources: tuple[str, ...],
    book_sources: tuple[str, ...],
    seconds: dict[str, float | None],
    *,
    live_only: bool = False,
) -> list[ScrapeResult]:
    """Scrape all enabled sources for one league in parallel."""

    async def timed(source: str) -> ScrapeResult:
        started = time.perf_counter()
        result = await scrape_source_league(source, league, live_only=live_only)
        seconds[source] = time.perf_counter() - started
        return result

    return list(
        await asyncio.gather(*(timed(source) for source in (*dfs_sources, *book_sources)))
    )


def _accumulate_results(
    accumulators: dict[str, list[dict]],
    results: list[ScrapeResult],
    coverage: dict[str, dict],
) -> None:
    for result in results:
        coverage[result.coverage_key] = result.to_dict()
        if result.props:
            accumulators[result.source].extend(result.props)


def _source_has_props(accumulators: dict[str, list[dict]], sources: tuple[str, ...]) -> bool:
    return any(len(accumulators.get(source, [])) > 0 for source in sources)


def normalize_league_flag_argv(argv: list[str] | None) -> list[str] | None:
    """Lowercase per-league shorthand flags so --WNBA matches --wnba."""
    if argv is None:
        return None
    league_flags = {f"--{lg.lower()}" for lg in PIPELINE_LEAGUES}
    return [
        token.lower() if token.lower() in league_flags else token
        for token in argv
    ]


def merge_leagues_from_args(args: argparse.Namespace) -> tuple[str, ...] | None:
    """Union --leagues with any --<league> shorthand flags; empty means all leagues."""
    shorthand = [
        lg for lg in PIPELINE_LEAGUES if getattr(args, lg.lower(), False)
    ]
    from_csv = parse_leagues(args.leagues) or ()
    merged = tuple(dict.fromkeys((*from_csv, *shorthand)))
    return merged if merged else None


def _apply_deprecated_flags(args: argparse.Namespace) -> argparse.Namespace:
    """Map legacy skip/only flags onto --dfs/--books/--leagues/--scrape-only."""
    if getattr(args, "betr_only", False):
        warnings.warn(
            "--betr-only is deprecated; use --dfs betr --scrape-only",
            DeprecationWarning,
            stacklevel=2,
        )
        args.dfs = "betr"
        args.scrape_only = True
    if getattr(args, "dk_only", False):
        warnings.warn(
            "--dk-only is deprecated; use --books dk --scrape-only",
            DeprecationWarning,
            stacklevel=2,
        )
        args.books = "dk"
        args.scrape_only = True
    if getattr(args, "skip_betr", False):
        warnings.warn(
            "--skip-betr is deprecated; partial book runs always refresh all dfs",
            DeprecationWarning,
            stacklevel=2,
        )
    if getattr(args, "skip_dk", False):
        warnings.warn(
            "--skip-dk is deprecated; use --books fd (etc.)",
            DeprecationWarning,
            stacklevel=2,
        )
        if args.books is None:
            args.books = "fd"
        else:
            args.books = ",".join(
                b for b in args.books.split(",") if b.strip().lower() != "dk"
            )
    if getattr(args, "skip_fd", False):
        warnings.warn(
            "--skip-fd is deprecated; use --books dk",
            DeprecationWarning,
            stacklevel=2,
        )
        if args.books is None:
            args.books = "dk"
        else:
            args.books = ",".join(
                b for b in args.books.split(",") if b.strip().lower() != "fd"
            )
    if getattr(args, "league", None) and not getattr(args, "leagues", None):
        warnings.warn(
            "--league is deprecated; use --leagues",
            DeprecationWarning,
            stacklevel=2,
        )
        args.leagues = args.league
    return args


def _format_book_table(stats: dict) -> list[str]:
    books = [
        (SOURCE_LABELS[book], f"{stats[f'{book}_player_markets']:,}", f"{stats[f'{book}_props']:,}")
        for book in BOOK_SOURCES
        if stats.get(f"{book}_props")
    ]
    rows = [("Sportsbook", "Props", "Lines"), *books]
    name_width, props_width, lines_width = (max(map(len, column)) for column in zip(*rows, strict=True))
    header, *body = [
        f"{name:<{name_width}}  | {props:^{props_width}} | "
        + (f"{lines:^{lines_width}}" if index == 0 else f"{lines:>{lines_width}}")
        for index, (name, props, lines) in enumerate(rows)
    ]
    return [header, "-" * len(header), *body]


def format_refresh_summary(stats: dict) -> str:
    """The ``refresh summary`` block: DFS lines by outcome, then the sharp books."""
    total = stats["betr_props"]
    outcomes = [
        (label, count)
        for label, count in (
            ("Priced", stats["matched_keys"]),
            ("Unpriced", stats["unmatched_betr"]),
        )
        if count
    ]
    heading, *rows = format_columns(
        [
            (f"{SOURCE_LABELS['betr']} lines", f"{total:,}", ""),
            *((label, f"{count:,}", f"{count / total:.0%}") for label, count in outcomes),
        ],
        "<>>",
    )

    return "\n".join(
        [
            "refresh summary",
            heading,
            *(f"{row}  {bar(count, total)}" for row, (_, count) in zip(rows, outcomes, strict=True)),
            "",
            *_format_book_table(stats),
        ]
    )


def format_board_line(board: list[dict], *, elapsed: float, min_ev: float | None) -> str:
    """The closing ``board`` block of ``./ev``: rows on the board, +EV count, run time."""
    plus_ev = sum(1 for row in board if row.get("plus_ev"))
    line = f"board\n{len(board):,} rows · {plus_ev:,} +EV · {elapsed:.1f}s"
    if min_ev is not None:
        line += f" · min EV {min_ev:.1%}"
    return line


def _rule_heading(block: str, *, color: bool) -> str:
    name, newline, rest = block.partition("\n")
    heading = f"──── {name.upper()} ────"
    if color:
        heading = f"\033[1m{heading}\033[0m"
    return f"{heading}{newline}{rest}"


def format_closing_output(
    *,
    stats: dict,
    board: list[dict],
    run_diff: dict | None,
    previous_count: int,
    timing: str,
    elapsed: float,
    min_ev: float | None,
    color: bool,
) -> list[str]:
    """The messages ``./ev`` logs once a scan is done, in print order, the board line last."""
    diff_block = format_run_diff_summary(run_diff, previous_count=previous_count)
    new_ids = {row["id"] for row in run_diff["new"]} if run_diff and diff_block else set()
    blocks = (
        diff_block,
        timing,
        format_refresh_summary(stats),
        format_ranked_plays(
            board,
            color=color,
            is_new=lambda row: build_opportunity_row_id(row) in new_ids,
        ),
        format_board_line(board, elapsed=elapsed, min_ev=min_ev),
    )
    return [_rule_heading(block, color=color) for block in blocks if block]


def run_refresh(
    *,
    data_dir: str | Path = DEFAULT_DATA_DIR,
    skip_scrape: bool = False,
    scrape_only: bool = False,
    dfs: tuple[str, ...] | None = None,
    books: tuple[str, ...] | None = None,
    leagues: tuple[str, ...] | None = None,
    min_ev: float | None = None,
    top_n: int | None = 15,
    skip_expiry_check: bool = False,
    include_flat_lines: bool = False,
    timing: bool = False,
    live_only: bool = False,
    cli_sink: _CliSink | None = None,
) -> int:
    """
    Run scrape → normalize → EV pipeline.

    Returns process exit code (0 success, 1 failure).
    """
    timer = PipelineTimer()
    data_path = Path(data_dir)
    run_id = str(uuid.uuid4())
    dfs_sources, book_sources, league_list = _resolve_run_scope(
        dfs=dfs,
        books=books,
        leagues=leagues,
        scrape_only=scrape_only,
    )
    full_run = _is_full_run(dfs_sources, book_sources, league_list)
    mode = "skip_scrape" if skip_scrape else ("scrape_only" if scrape_only else "full")
    unscraped: list[str] = []
    step_numbers = itertools.count(1)
    step_labels = [
        *([] if skip_scrape else [f"scrape {league}" for league in league_list]),
        "normalize saved boards" if skip_scrape else "normalize",
        *([] if scrape_only else ["match and price"]),
    ]
    label_width = max(map(len, step_labels))

    @contextmanager
    def step(label: str, detail: Callable[[], str] | None = None) -> Iterator[None]:
        number = next(step_numbers)
        if number == 1:
            logger.info(_rule_heading("run", color=color))
        counter = f"[{number}/{len(step_labels)}]"
        line = f"{counter} {label}"
        padded = f"{counter} {label:<{label_width}}"
        if cli_sink is None or not cli_sink.live_enabled:
            logger.info(line)
            with timer.stage(label, detail):
                yield
            return

        started = time.perf_counter()
        beside = detail or str

        def render(frame: str) -> str:
            return f"{padded}  {frame} {time.perf_counter() - started:5.1f}s  {beside()}".rstrip()

        try:
            with cli_sink.live(render), timer.stage(label, detail):
                yield
        finally:
            logger.info(f"{padded}  {time.perf_counter() - started:7.1f}s  {beside()}".rstrip())

    color = sys.stderr.isatty()
    priced: tuple[dict, EvScan, float] | None = None
    lock_stack = ExitStack()
    lock_stack.enter_context(pipeline_run_lock(data_path))
    try:
        if skip_scrape:
            with step("normalize saved boards"):
                normalize_all(data_path)
        else:
            prior_ev_path = data_path / PRICED_BOARD_FILENAME
            prior_run_id, _ = load_wrapped_board(prior_ev_path)

            # Before any wipe: a dead token must leave the last good board on disk.
            if "betr" in dfs_sources:
                with timer.stage("betr auth"):
                    try:
                        _preflight_betr_auth(skip_expiry_check=skip_expiry_check)
                    except BetrAuthError as exc:
                        logger.error(f"betr auth failed: {exc}")
                        logger.error(BETR_AUTH_FIX_HINT)
                        write_scrape_coverage(
                            data_path / SCRAPE_COVERAGE_FILENAME,
                            run_id=run_id,
                            mode=mode,
                            dfs_sources=dfs_sources,
                            book_sources=book_sources,
                            leagues=league_list,
                            sources=_betr_auth_failure_coverage(league_list, str(exc)),
                            ev_eligible=False,
                            previous_run_id=prior_run_id,
                        )
                        return 1

            if full_run:
                wipe_files(data_path, list(all_pipeline_artifacts()))
            else:
                wipe_files(
                    data_path,
                    artifacts_for_sources(
                        DFS_SOURCES,
                        book_sources,
                        include_ev=not scrape_only,
                        include_shared=True,
                    ),
                )

            accumulators: dict[str, list[dict]] = {
                source: [] for source in (*dfs_sources, *book_sources)
            }
            coverage: dict[str, dict] = {}

            for league in league_list:
                seconds: dict[str, float | None] = dict.fromkeys((*dfs_sources, *book_sources))
                with step(f"scrape {league}", partial(format_source_times, seconds)):
                    try:
                        results = asyncio.run(
                            _scrape_league_sources(
                                league,
                                dfs_sources,
                                book_sources,
                                seconds,
                                live_only=live_only,
                            )
                        )
                    except Exception as exc:
                        logger.error(f"scrape failed for league {league}: {exc}")
                        return 1
                    _accumulate_results(accumulators, results, coverage)

            logger.debug(f"scrape coverage: {format_coverage_summary(coverage)}")
            for key in failed_sources(coverage, dfs_sources + book_sources):
                logger.warning(f"{key} failed: {coverage[key].get('error')}")

            with step("normalize"):
                normalized_chunks: list[list[dict]] = []
                for source in (*dfs_sources, *book_sources):
                    raw_props = accumulators[source]
                    if not raw_props:
                        logger.debug(f"{source}: no props across leagues, skipping board write")
                        continue
                    normalized_chunks.append(
                        persist_source_boards(
                            data_path,
                            run_id=run_id,
                            source=source,
                            raw_props=raw_props,
                        )
                    )
                if normalized_chunks:
                    persist_unified_board(
                        data_path,
                        run_id=run_id,
                        normalized_chunks=normalized_chunks,
                    )

            dfs_ok = _source_has_props(accumulators, dfs_sources)
            books_ok = _source_has_props(accumulators, book_sources)
            ev_eligible = dfs_ok and books_ok and not scrape_only

            write_scrape_coverage(
                data_path / SCRAPE_COVERAGE_FILENAME,
                run_id=run_id,
                mode=mode,
                dfs_sources=dfs_sources,
                book_sources=book_sources,
                leagues=league_list,
                sources=coverage,
                ev_eligible=ev_eligible,
                previous_run_id=prior_run_id,
            )

            if scrape_only:
                logger.success("scrape-only complete (no EV scan)")
                return 0

            unscraped = unscraped_leagues(coverage, dfs_sources, book_sources)
            if not dfs_ok or not books_ok:
                if unscraped:
                    logger.error(
                        "EV requires at least one dfs source and one book with props "
                        f"(dfs_ok={dfs_ok}, books_ok={books_ok}); "
                        f"couldn't scrape: {', '.join(unscraped)}"
                    )
                    return 1
                logger.info(
                    "no props to price "
                    f"(dfs_ok={dfs_ok}, books_ok={books_ok}); publishing an empty board"
                )
                save_wrapped_board(data_path / PRICED_BOARD_FILENAME, run_id=run_id, props=[])
                save_last_good_board(data_path)
                return 0

        if scrape_only:
            return 0

        betr_path = data_path / BETR_NORMALIZED
        dk_path = data_path / DK_NORMALIZED
        if not betr_path.exists() and not dk_path.exists():
            logger.error(f"no normalized boards in {data_path}; run scrape first")
            return 1

        with step("match and price"):
            expected_run_id = None if skip_scrape else run_id
            active_sources = (
                None
                if skip_scrape
                else (*dfs_sources, *book_sources)
            )
            betr_props, dk_props, fd_props, espn_props = load_comparison_inputs(
                data_path,
                expected_run_id=expected_run_id,
                active_sources=active_sources,
            )
            if not betr_props:
                logger.error("missing betr normalized props for EV scan")
                return 1
            if not dk_props and not fd_props and not espn_props:
                logger.error(
                    "missing sharp book normalized props for EV scan "
                    "(need dk, fd, and/or espn)"
                )
                return 1

            stats = persist_match_diagnostics(
                data_path,
                betr_props,
                dk_props,
                fd_props=fd_props or None,
                espn_props=espn_props or None,
                include_flat_lines=include_flat_lines,
            )
            scan = run_ev_scan(
                data_path,
                normalize_first=False,
                min_ev=min_ev,
                top_n=top_n,
                include_flat_lines=include_flat_lines,
                expected_run_id=expected_run_id,
                active_sources=active_sources,
                diff_leagues=None if skip_scrape else league_list,
            )
        priced = (stats, scan, timer.total_elapsed())
        if skip_scrape:
            return 0
        if not scan.opportunities and unscraped:
            logger.error(f"no rows and couldn't scrape: {', '.join(unscraped)}")
            (data_path / PRICED_BOARD_FILENAME).unlink(missing_ok=True)
            return 1
        save_last_good_board(data_path)
        return 0
    finally:
        timing_block = timer.format_summary(total=timer.total_elapsed()) if timing else ""
        if priced:
            stats, scan, elapsed = priced
            messages = format_closing_output(
                stats=stats,
                board=scan.opportunities,
                run_diff=scan.run_diff,
                previous_count=scan.previous_count,
                timing=timing_block,
                elapsed=elapsed,
                min_ev=min_ev,
                color=color,
            )
        else:
            messages = [_rule_heading(timing_block, color=color)] if timing_block else []
        for message in messages:
            logger.info(message)
        lock_stack.close()


def _top_n_arg(value: str) -> int | None:
    """``--top-n`` value: a positive int, or ``all`` for every ranked row (``None``)."""
    if value.lower() == "all":
        return None
    try:
        top_n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"expected a positive integer or 'all', got {value!r}"
        ) from None
    if top_n < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1 or 'all', got {top_n}")
    return top_n


def build_parser() -> argparse.ArgumentParser:
    """CLI argument parser for run_refresh."""
    parser = argparse.ArgumentParser(
        prog="./ev",
        description=(
            "Scrape DFS and sportsbook boards, normalize, and run the +EV scan."
        ),
        formatter_class=_HelpFormatter,
        add_help=False,
        epilog=(
            "Examples:\n"
            "  ./ev                        all leagues, full scrape + EV\n"
            "  ./ev --skip-scrape --wnba   reuse boards, WNBA only\n"
            "  ./ev --mlb --min-ev 0.02    MLB with EV >= 2%\n"
            "\n"
            "Ctrl-C stops a run cleanly (exit 130).\n"
            "See also: ./loop --help  (timed re-runs with desktop toasts)"
        ),
    )

    mode = parser.add_argument_group("Run mode")
    mode.add_argument(
        "-h",
        "--help",
        action="help",
        help="show this help message and exit",
    )
    mode.add_argument(
        "--skip-scrape",
        action="store_true",
        help="reuse boards on disk; normalize and run EV scan only",
    )
    mode.add_argument(
        "--live-only",
        action="store_true",
        help="scrape only in-progress games and live props (skips pregame; FanDuel live is NBA only)",
    )
    mode.add_argument(
        "--scrape-only",
        action="store_true",
        help="scrape and normalize only; skip EV scan",
    )

    scope = parser.add_argument_group("Scope")
    scope.add_argument(
        "--dfs",
        type=str,
        default=None,
        metavar="APPS",
        help="comma-separated DFS apps (betr, …); default: all configured",
    )
    scope.add_argument(
        "--books",
        type=str,
        default=None,
        metavar="BOOKS",
        help="comma-separated sportsbooks (dk, fd, espn); default: all configured",
    )

    leagues = parser.add_argument_group("Leagues")
    leagues.add_argument(
        "--leagues",
        type=str,
        default=None,
        metavar="LIST",
        help=(
            "comma-separated leagues; unions with --mlb, --nba, --wnba; "
            "default: all configured"
        ),
    )
    for league in PIPELINE_LEAGUES:
        leagues.add_argument(
            f"--{league.lower()}",
            action="store_true",
            help=f"include {league} (shorthand for --leagues {league.lower()})",
        )

    ev_out = parser.add_argument_group("EV output")
    ev_out.add_argument(
        "--min-ev",
        type=float,
        default=None,
        metavar="FRAC",
        help="keep rows with EV >= FRAC (e.g. 0.02 for 2%%); omit for no filter",
    )
    ev_out.add_argument(
        "--top-n",
        type=_top_n_arg,
        default=15,
        metavar="N",
        help="max ranked rows written to priced_board.json, or 'all'",
    )
    ev_out.add_argument(
        "--include-flat-lines",
        action="store_true",
        help="include Betr integer lines (push risk) in the EV scan",
    )

    advanced = parser.add_argument_group("Advanced")
    advanced.add_argument(
        "--data-dir",
        default=DEFAULT_DATA_DIR,
        metavar="DIR",
        help="processed data directory",
    )
    advanced.add_argument(
        "--skip-expiry-check",
        action="store_true",
        help="skip Betr JWT expiry check before scrape (not recommended)",
    )
    advanced.add_argument(
        "--timing",
        action="store_true",
        help="print wall-clock timing per league scrape",
    )
    parser.add_argument("--betr-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--dk-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--skip-betr", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--skip-dk", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--skip-fd", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--league", type=str, default=None, help=argparse.SUPPRESS)
    return parser


_WARNING_LEVEL_NO = logger.level("WARNING").no
_INFO_LEVEL_NO = logger.level("INFO").no
_LEVEL_COLUMN = " " * len(f"{'':<8} ")


def _cli_format(record: Record) -> str:
    if record["level"].no >= _WARNING_LEVEL_NO:
        return "<level>{level: <8}</level> {message}\n{exception}"
    if record["level"].no < _INFO_LEVEL_NO:
        if "\n" in record["message"]:
            record["extra"]["aligned"] = record["message"].replace("\n", "\n" + _LEVEL_COLUMN)
            return "\n{level: <8} {extra[aligned]}\n{exception}"
        return "{level: <8} {message}\n{exception}"
    if "\n" in record["message"]:
        return "\n{message}\n{exception}"
    return "{message}\n{exception}"


_CLEAR_LINE = "\r\033[2K"
_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class _CliSink:
    def __init__(self, stream: TextIO, *, live_enabled: bool) -> None:
        self.stream = stream
        self.live_enabled = live_enabled
        self._lock = threading.Lock()
        self._live = False

    def write(self, message: str) -> None:
        with self._lock:
            if self._live:
                self.stream.write(_CLEAR_LINE)
            self.stream.write(message)

    def flush(self) -> None:
        self.stream.flush()

    @contextmanager
    def live(self, render: Callable[[str], str]) -> Iterator[None]:
        """Redraw ``render(spinner_frame)`` on the bottom line until the block exits."""
        stop = threading.Event()

        def tick() -> None:
            for frame in itertools.cycle(_SPINNER):
                width = shutil.get_terminal_size().columns - 1
                with self._lock:
                    self.stream.write(f"{_CLEAR_LINE}{render(frame)[:width]}")
                    self.stream.flush()
                if stop.wait(0.1):
                    return

        ticker = threading.Thread(target=tick, daemon=True)
        self._live = True
        ticker.start()
        try:
            yield
        finally:
            stop.set()
            ticker.join()
            with self._lock:
                self._live = False
                self.stream.write(_CLEAR_LINE)


def configure_logging(stream: TextIO = sys.stderr) -> _CliSink:
    """At ``LOGURU_LEVEL`` (default INFO): ``LEVEL    message`` from WARNING up and below INFO,
    else the message alone, a multi-line block after one blank line."""
    level = os.getenv("LOGURU_LEVEL", "INFO")
    shows_info = logger.level(level).no <= logger.level("INFO").no
    sink = _CliSink(stream, live_enabled=stream.isatty() and shows_info)
    logger.remove()
    logger.add(sink, level=level, format=_cli_format)
    return sink


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint."""
    cli_sink = configure_logging()
    os.chdir(_backend_root())
    argv = normalize_league_flag_argv(argv)
    args = build_parser().parse_args(argv)
    args = _apply_deprecated_flags(args)

    if args.skip_scrape and args.scrape_only:
        logger.error("--skip-scrape and --scrape-only are mutually exclusive")
        raise SystemExit(1)
    if args.skip_scrape and args.live_only:
        logger.error("--live-only filters the scrape, so it cannot combine with --skip-scrape")
        raise SystemExit(1)

    try:
        dfs = parse_csv_sources(args.dfs, valid=DFS_SOURCES, label="dfs")
        books = parse_csv_sources(args.books, valid=BOOK_SOURCES, label="books")
        leagues = merge_leagues_from_args(args)
    except ValueError as exc:
        logger.error(str(exc))
        raise SystemExit(1) from exc

    signal.signal(signal.SIGTERM, lambda *_: signal.raise_signal(signal.SIGINT))
    try:
        code = run_refresh(
            cli_sink=cli_sink,
            data_dir=args.data_dir,
            skip_scrape=args.skip_scrape,
            scrape_only=args.scrape_only,
            dfs=dfs,
            books=books,
            leagues=leagues,
            min_ev=args.min_ev,
            top_n=args.top_n,
            skip_expiry_check=args.skip_expiry_check,
            include_flat_lines=args.include_flat_lines,
            timing=args.timing,
            live_only=args.live_only,
        )
    except KeyboardInterrupt:
        logger.warning("run stopped by interrupt")
        raise SystemExit(130) from None
    raise SystemExit(code)


if __name__ == "__main__":
    main()
