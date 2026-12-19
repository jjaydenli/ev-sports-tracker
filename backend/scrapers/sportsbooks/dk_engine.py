"""DraftKings sportsbook scraper via the internal markets API."""

import asyncio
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
    fetch_league_all_markets,
    fetch_league_events,
)

DEFAULT_LEAGUE = "nba"
HTTPX_LIMITS = httpx.Limits(max_connections=32, max_keepalive_connections=16)


class DraftKingsEngine(BaseScraper):
    sportsbook_name = "DraftKings"

    def __init__(
        self,
        markets: list[str] | None = None,
        league: str = DEFAULT_LEAGUE,
        live_only: bool = False,
    ):
        self.live_only = live_only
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
        if not payload:
            return [], set(), {}, {}

        game_map = build_event_game_map(payload)
        start_map = build_event_start_map(payload)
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
            pregame_task = (
                None
                if self.live_only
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
                slate = await fetch_league_events(client, self.league)
                event_ids, live_event_ids, event_game_map, event_start_map = (
                    self._resolve_event_ids(slate)
                )
                live_rows = (
                    await fetch_league_all_markets(
                        client,
                        self.league,
                        list(live_ou),
                        stat_categories=live_ou,
                        milestone_categories=live_milestone,
                    )
                    if live_event_ids and live_ou
                    else []
                )
            except BaseException:
                if pregame_task:
                    pregame_task.cancel()
                    await asyncio.gather(pregame_task, return_exceptions=True)
                raise
            pregame_rows = await pregame_task if pregame_task else []

        if not event_ids:
            logger.debug("No DraftKings event IDs available to scrape.")
            return []

        pregame_event_ids = set(event_ids) - live_event_ids
        all_props = [r for r in pregame_rows if r["event_id"] in pregame_event_ids]
        for row in live_rows:
            if row["event_id"] in live_event_ids:
                row["is_live"] = True
                all_props.append(row)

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
    league: str = DEFAULT_LEAGUE,
) -> int:
    """Scrape DraftKings and persist the master board; return prop count."""
    engine = DraftKingsEngine(league=league)
    props = await engine.run(output_path)
    if not props:
        raise RuntimeError("draftkings scrape returned no props — check slate and subcategories")
    logger.success(f"draftkings scrape: saved {len(props)} props to {output_path}")
    return len(props)


async def main():
    """Scrape DraftKings props and persist the master board."""
    await run_dk_scrape()


if __name__ == "__main__":
    asyncio.run(main())
