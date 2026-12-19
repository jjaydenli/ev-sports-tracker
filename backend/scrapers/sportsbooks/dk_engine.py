"""DraftKings sportsbook scraper via the internal markets API."""

import asyncio
import re
from typing import Any

import httpx
from loguru import logger

from config.api_headers import DK_BASE_HEADERS
from config.dk_subcategories import subcategories_for_league
from scrapers.base_scraper import BaseScraper
from scrapers.sportsbooks.block_ledger import BlockLedger
from scrapers.sportsbooks.dk_api import (
    LIVE_EVENT_STATUSES,
    SCRAPABLE_EVENT_STATUSES,
    build_event_game_map,
    build_event_start_map,
    extract_event_ids,
    fetch_event_all_markets,
    fetch_league_all_markets,
    fetch_league_events,
    warm_up_dk_session,
)

DEFAULT_LEAGUE = "nba"
EVENT_ID_FROM_URL = re.compile(r"/event/[^/]+/(\d+)")
# Reuse connections across ~21 parallel subcategory calls per event.
HTTPX_LIMITS = httpx.Limits(max_connections=32, max_keepalive_connections=16)


def extract_event_id_from_url(url: str) -> str | None:
    """Parse a DraftKings event ID from a sportsbook event URL."""
    match = EVENT_ID_FROM_URL.search(url)
    return match.group(1) if match else None


def parse_event_ids(
    *,
    event_ids: list[str] | None = None,
    game_urls: list[str] | None = None,
) -> list[str]:
    """Resolve unique event IDs from explicit IDs or game URLs."""
    resolved: list[str] = []
    seen: set[str] = set()

    for event_id in event_ids or []:
        if event_id and event_id not in seen:
            seen.add(event_id)
            resolved.append(event_id)

    for url in game_urls or []:
        parsed_id = extract_event_id_from_url(url)
        if parsed_id and parsed_id not in seen:
            seen.add(parsed_id)
            resolved.append(parsed_id)

    return resolved


class DraftKingsEngine(BaseScraper):
    sportsbook_name = "DraftKings"

    def __init__(
        self,
        event_ids: list[str] | None = None,
        game_urls: list[str] | None = None,
        markets: list[str] | None = None,
        league: str = DEFAULT_LEAGUE,
        live_only: bool = False,
    ):
        self.live_only = live_only
        self.explicit_event_ids = parse_event_ids(
            event_ids=event_ids, game_urls=game_urls
        )
        self.league = league
        self.subs = subcategories_for_league(league)
        self.stat_categories = self.subs.pregame.ou
        self.milestone_categories = self.subs.pregame.configured_milestone
        self.markets = markets or list(self.stat_categories.keys())
        self.block_ledger = BlockLedger()

    async def authenticate(self) -> str | None:
        return None

    def _resolve_event_ids(
        self, payload: dict[str, Any] | None
    ) -> tuple[list[str], set[str], dict[str, str], dict[str, str]]:
        """Return (all_event_ids, live_event_ids, event_id -> game map, event_id -> start)."""
        if self.explicit_event_ids:
            return self.explicit_event_ids, set(), {}, {}
        if not payload:
            return [], set(), {}, {}

        game_map = build_event_game_map(payload)
        start_map = build_event_start_map(payload)
        # Live detection runs for every league, not just MLB: a league with no
        # configured live subCategoryIds yet still ends up skipped correctly in
        # scrape() (`if not live_ou: continue`), so this is behavior-neutral
        # until a league's live ids land — at which point no engine change is
        # needed to pick them up.
        all_ids = extract_event_ids(
            payload, statuses=SCRAPABLE_EVENT_STATUSES | LIVE_EVENT_STATUSES
        )
        live_ids = set(extract_event_ids(payload, statuses=LIVE_EVENT_STATUSES))

        logger.debug(
            f"discovered {len(all_ids)} {self.league.upper()} events from league slate "
            f"({len(live_ids)} live)"
        )
        return all_ids, live_ids, game_map, start_map

    async def scrape(self) -> list[dict[str, Any]]:
        scrape_categories = self.subs.pregame.configured_ou
        if not scrape_categories:
            logger.error(
                f"no configured DK subCategoryIds for league {self.league!r} "
                f"(probe and update dk_subcategories.py)"
            )
            return []

        unknown_markets = set(self.markets) - set(self.stat_categories)
        if unknown_markets:
            logger.error(f"Unknown DK markets: {sorted(unknown_markets)}")
            return []

        markets_to_scrape = [m for m in self.markets if m in scrape_categories]
        if not markets_to_scrape:
            logger.error(f"no scrapeable DK markets for league {self.league!r}")
            return []

        live_ou = self.subs.live.configured_ou
        live_milestone = self.subs.live.configured_milestone
        self.block_ledger = BlockLedger()

        async with httpx.AsyncClient(
            headers=DK_BASE_HEADERS,
            follow_redirects=True,
            timeout=15.0,
            limits=HTTPX_LIMITS,
            event_hooks={"response": [self.block_ledger.record]},
        ) as client:
            league_task = (
                None
                if self.explicit_event_ids or self.live_only
                else asyncio.create_task(
                    fetch_league_all_markets(
                        client,
                        self.league,
                        markets_to_scrape,
                        stat_categories=scrape_categories,
                        milestone_categories=self.milestone_categories,
                    )
                )
            )
            try:
                if self.explicit_event_ids:
                    await warm_up_dk_session(client, self.league)
                    slate = None
                else:
                    slate = await fetch_league_events(client, self.league)
            except BaseException:
                if league_task:
                    league_task.cancel()
                    await asyncio.gather(league_task, return_exceptions=True)
                raise
            event_ids, live_event_ids, event_game_map, event_start_map = (
                self._resolve_event_ids(slate)
            )
            pregame_per_game = bool(self.explicit_event_ids) and not self.live_only
            tasks = []
            task_meta: list[tuple[str, bool]] = []  # (event_id, is_live)
            for event_id in event_ids:
                is_live = event_id in live_event_ids
                if is_live and live_ou:
                    tasks.append(
                        fetch_event_all_markets(
                            client,
                            event_id,
                            list(live_ou.keys()),
                            stat_categories=live_ou,
                            milestone_categories=live_milestone,
                        )
                    )
                elif not is_live and pregame_per_game:
                    tasks.append(
                        fetch_event_all_markets(
                            client,
                            event_id,
                            markets_to_scrape,
                            stat_categories=scrape_categories,
                            milestone_categories=self.milestone_categories,
                        )
                    )
                else:
                    continue
                task_meta.append((event_id, is_live))

            results = await asyncio.gather(*tasks, return_exceptions=True)
            league_rows = await league_task if league_task else []

        if not event_ids:
            logger.debug("No DraftKings event IDs available to scrape.")
            return []

        pregame_event_ids = set(event_ids) - live_event_ids
        all_props = [r for r in league_rows if r["event_id"] in pregame_event_ids]
        for (event_id, is_live), result in zip(task_meta, results, strict=True):
            if isinstance(result, Exception):
                logger.error(f"draftkings fetch failed for {event_id}: {result}")
                continue
            if not isinstance(result, list):
                continue
            for row in result:
                row["event_id"] = event_id
                if is_live:
                    row["is_live"] = True
            all_props.extend(result)

        for row in all_props:
            row["league"] = self.league.upper()
            game = event_game_map.get(row["event_id"])
            if game:
                row["game"] = game
            event_start = event_start_map.get(row["event_id"], "")
            if event_start:
                row["event_start"] = event_start

        logger.debug(
            f"fetched {len(all_props)} props from {len(event_ids)} events "
            f"({len(live_event_ids)} live) x {len(markets_to_scrape)} markets"
        )
        return all_props


DK_MASTER_BOARD_PATH = "data/processed/dk_master_board.json"


async def run_dk_scrape(
    output_path: str = DK_MASTER_BOARD_PATH,
    *,
    event_ids: list[str] | None = None,
    game_urls: list[str] | None = None,
    league: str = DEFAULT_LEAGUE,
) -> int:
    """Scrape DraftKings and persist the master board; return prop count."""
    engine = DraftKingsEngine(
        event_ids=event_ids, game_urls=game_urls, league=league
    )
    props = await engine.run(output_path)
    if not props:
        raise RuntimeError("draftkings scrape returned no props — check slate and subcategories")
    logger.success(f"draftkings scrape: saved {len(props)} props to {output_path}")
    return len(props)


async def main(
    event_ids: list[str] | None = None,
    game_urls: list[str] | None = None,
):
    """Scrape DraftKings props and persist the master board."""
    await run_dk_scrape(event_ids=event_ids, game_urls=game_urls)


if __name__ == "__main__":
    asyncio.run(main())
