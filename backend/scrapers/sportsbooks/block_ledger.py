"""Per-URL final HTTP outcome ledger shared by sportsbook scrapers."""

import asyncio
from collections import Counter
from collections.abc import Awaitable, Sequence
from typing import Any

import httpx
from loguru import logger

BLOCKED_STATUSES = frozenset({403, 429})


class BlockLedger:
    """Final HTTP outcome per URL, fed by the scrape client's ``event_hooks``.

    Keyed by URL so a request that 403s and then succeeds on retry counts as
    served; only a URL's last answer decides whether it failed or was blocked.
    """

    def __init__(self) -> None:
        self._last_status: dict[str, int | None] = {}
        self._unreadable: list[str] = []

    @property
    def event_hooks(self) -> dict[str, list[Any]]:
        return {"request": [self.record_sent], "response": [self.record]}

    async def record_sent(self, request: httpx.Request) -> None:
        self._last_status[str(request.url)] = None

    async def record(self, response: httpx.Response) -> None:
        self._last_status[str(response.request.url)] = response.status_code

    async def gather[T](
        self,
        jobs: Sequence[tuple[str, Awaitable[T]]],
        *,
        fatal: type[Exception] | tuple[type[Exception], ...] = (),
    ) -> list[T | None]:
        """Run labelled fetches together; one that raises is logged, counted failed, and None.

        A ``fatal`` error is raised instead.
        """
        results = await asyncio.gather(*(job for _, job in jobs), return_exceptions=True)
        kept: list[T | None] = []
        for (label, _), result in zip(jobs, results, strict=True):
            if isinstance(result, fatal):
                raise result
            if isinstance(result, BaseException):
                self._unreadable.append(type(result).__name__)
                logger.error(f"{label} fetch failed: {result!r}")
                kept.append(None)
            else:
                kept.append(result)
        return kept

    @property
    def requests(self) -> int:
        return len(self._last_status)

    @property
    def _failures(self) -> list[str]:
        statuses = self._last_status.values()
        return [
            "no reply" if s is None else str(s) for s in statuses if s is None or s >= 400
        ] + self._unreadable

    @property
    def failed(self) -> int:
        """Requests whose last answer is missing, 400 and up, or could not be read."""
        return len(self._failures)

    @property
    def blocked(self) -> int:
        return sum(1 for status in self._last_status.values() if status in BLOCKED_STATUSES)

    @property
    def failure_summary(self) -> str:
        """For example ``3/23 requests failed (403 x2, no reply x1)``."""
        causes = Counter(self._failures)
        detail = (
            next(iter(causes))
            if len(causes) == 1
            else ", ".join(f"{cause} x{count}" for cause, count in causes.most_common())
        )
        return f"{self.failed}/{self.requests} requests failed ({detail})"
