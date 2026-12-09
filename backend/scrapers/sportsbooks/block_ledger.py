"""Per-URL final HTTP status ledger shared by sportsbook scrapers."""

import httpx

BLOCKED_STATUSES = frozenset({403, 429})


class BlockLedger:
    """Final HTTP status per URL, fed by a response hook on the scrape client.

    Keyed by URL so a request that 403s and then succeeds on retry counts as
    served; only a URL whose last response is a blocked status counts as blocked.
    """

    def __init__(self) -> None:
        self._last_status: dict[str, int] = {}

    async def record(self, response: httpx.Response) -> None:
        self._last_status[str(response.request.url)] = response.status_code

    @property
    def requests(self) -> int:
        return len(self._last_status)

    @property
    def blocked(self) -> int:
        return sum(1 for status in self._last_status.values() if status in BLOCKED_STATUSES)
