"""Wall-clock timing helpers for pipeline_runner."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field

from config.pipeline_sources import SOURCE_GROUPS, SOURCE_LABELS
from core.ev_display import format_columns

_BAR_CELLS = 20
_EIGHTHS = " ▏▎▍▌▋▊▉"


@dataclass
class _Record:
    label: str
    own_row: bool = True
    elapsed: float = 0.0
    beside: str = ""


def bar(elapsed: float, total: float) -> str:
    eighths = round(elapsed / total * _BAR_CELLS * 8) if total > 0 else 0
    full, rest = divmod(eighths, 8)
    return "█" * full + (_EIGHTHS[rest] if rest else "")


@dataclass
class PipelineTimer:
    """Collect the durations of consecutive, non-nested stages."""

    _records: list[_Record] = field(default_factory=list)
    _started_at: float = field(default_factory=time.perf_counter)

    @contextmanager
    def stage(self, label: str, detail: Callable[[], str] | None = None) -> Iterator[None]:
        """Time a stage. One with ``detail`` gets its own summary row, ``detail()`` beside its bar."""
        record = _Record(label, own_row=detail is not None)
        self._records.append(record)
        started = time.perf_counter()
        try:
            yield
            if detail is not None:
                record.beside = detail()
        finally:
            record.elapsed = time.perf_counter() - started

    def total_elapsed(self) -> float:
        return time.perf_counter() - self._started_at

    def format_summary(self, *, total: float) -> str:
        """The ``timing`` block: one row per stage with a detail and one for all others,
        bars scaled to ``total`` seconds."""
        shown = [record for record in self._records if record.own_row]
        rest = [record.elapsed for record in self._records if not record.own_row]
        if rest:
            shown.append(_Record("processing", elapsed=sum(rest)))
        rows = (
            format_columns([(r.label, f"{r.elapsed:.2f}s") for r in shown], "<>") if shown else []
        )
        return "\n".join(
            [
                "timing",
                *(
                    f"{row}  {bar(record.elapsed, total):<{_BAR_CELLS}}  {record.beside}".rstrip()
                    for row, record in zip(rows, shown, strict=True)
                ),
            ]
        )


def _source_time(seconds: float | None) -> str:
    return f"{'…':>5}" if seconds is None else f"{seconds:>4.1f}s"


def format_source_times(seconds: Mapping[str, float | None]) -> str:
    """``Betr  3.1s │ DraftKings 22.9s · FanDuel     …``: DFS apps then books, each in configured order;
    ``None`` seconds is a source still running."""
    groups = (
        [f"{SOURCE_LABELS[source]} {_source_time(seconds[source])}" for source in group if source in seconds]
        for group in SOURCE_GROUPS
    )
    return " │ ".join(" · ".join(group) for group in groups if group)
