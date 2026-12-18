"""ESPN (TheScore Bet) scraper — GraphQL persisted-query O/U player props.

Lifecycle (BaseScraper): ``authenticate()`` mints the anonymous JWE once, then
``scrape()`` walks CompetitionPage → Lines section → games, then fetches each drawer
once per league (pregame and live), or game by game for a league without captured
milestone ids (per-event prop sections → drawers → drawer content), flattening each into
the shared master-board schema.
One Startup + one httpx client per run; drawer-content fetches are bounded + jittered
to stay gentle on Cloudflare/bot detection (decision 6).
"""

from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx
from loguru import logger

from config.api_headers import espn_client_headers
from config.espn_markets import (
    canonical_market_for_drawer,
    default_scrape_markets_for_league,
    known_markets_for_league,
    league_drawers,
)
from scrapers.base_scraper import BaseScraper
from scrapers.sportsbooks.block_ledger import BlockLedger
from scrapers.sportsbooks.espn_api import (
    ESPNGraphQLClient,
    count_espn_line_rows,
    fetch_drawer_content,
    fetch_event_prop_sections,
    fetch_games,
    fetch_league_drawer_content,
    fetch_lines_section_id,
    fetch_section_drawers,
    flatten_drawer_content,
    flatten_milestone_drawer_content,
    split_league_drawer,
)
from scrapers.sportsbooks.espn_auth import (
    ESPNAuthError,
    ensure_espn_token,
    resolve_app_version,
)

DEFAULT_CONCURRENCY = 4
DEFAULT_LEAGUE = "mlb"
_JITTER_SECONDS = 0.25
_MIN_GAMES_WITH_PROPS_TO_WARN = 2


class ESPNEngine(BaseScraper):
    sportsbook_name = "ESPN"

    def __init__(
        self,
        markets: list[str] | None = None,
        *,
        league: str,
        game_urls: list[str] | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
        live_only: bool = False,
    ):
        self.league = league
        self.markets = set(markets or default_scrape_markets_for_league(league))
        self.explicit_game_urls = game_urls or []
        self.concurrency = concurrency
        self.live_only = live_only
        self._install_id: str | None = None
        self._token: str | None = None
        self._client_headers: dict[str, str] | None = None
        self._event_start_map: dict[str, str] = {}
        self._event_game_map: dict[str, str] = {}
        self._event_live_map: dict[str, bool] = {}
        self.block_ledger = BlockLedger()
        self.missing_markets: list[str] = []

    async def authenticate(self) -> str | None:
        """Resolve the app version, then mint (or reuse) the anonymous JWE; returns the token."""
        self._client_headers = espn_client_headers(await resolve_app_version())
        async with httpx.AsyncClient(
            headers=self._client_headers, follow_redirects=True
        ) as client:
            self._install_id, self._token = await ensure_espn_token(client=client)
        return self._token

    async def _resolve_games(self, api: ESPNGraphQLClient) -> list[dict[str, Any]]:
        if self.explicit_game_urls:
            return [{"event_id": "", "canonical_url": url} for url in self.explicit_game_urls]

        section_id = await fetch_lines_section_id(api, self.league)
        if not section_id:
            logger.debug(f"no espn Lines section for {self.league}")
            return []
        all_games = await fetch_games(api, section_id)
        active = [
            g for g in all_games
            if str(g.get("status") or "").upper() in {"PRE_GAME", "IN_PLAY"}
        ]
        self._event_start_map = {
            g["event_id"]: g.get("start_time", "") for g in active if g.get("event_id")
        }
        self._event_game_map = {
            g["event_id"]: g.get("game", "") for g in active if g.get("event_id")
        }
        self._event_live_map = {
            g["event_id"]: True
            for g in active
            if g.get("event_id") and str(g.get("status") or "").upper() == "IN_PLAY"
        }
        skipped = len(all_games) - len(active)
        if skipped:
            logger.debug(
                f"skipped {skipped} non-active {self.league.upper()} games (FINAL/SUSPENDED/other)"
            )
        logger.debug(f"discovered {len(active)} {self.league.upper()} games from espn slate")
        if self.live_only:
            return [g for g in active if self._event_live_map.get(g.get("event_id", ""))]
        return active

    def _flatten(
        self, payload: dict[str, Any], *, event_id: str, drawer: dict[str, str]
    ) -> list[dict[str, Any]]:
        section_slug = drawer.get("section_slug")
        if drawer["kind"] == "ou":
            return flatten_drawer_content(
                payload,
                event_id=event_id,
                league=self.league,
                group_id=drawer["group_id"],
                section_slug=section_slug,
            )
        return flatten_milestone_drawer_content(
            payload,
            event_id=event_id,
            league=self.league,
            label_text=drawer["label_text"],
            section_slug=section_slug,
        )

    async def _scrape_drawer(
        self,
        api: ESPNGraphQLClient,
        semaphore: asyncio.Semaphore,
        *,
        event_id: str,
        drawer: dict[str, str],
    ) -> list[dict[str, Any]]:
        async with semaphore:
            await asyncio.sleep(random.uniform(0, _JITTER_SECONDS))
            payload = await fetch_drawer_content(
                api,
                drawer_id=drawer["drawer_id"],
                group_id=drawer["group_id"],
                section_slug=drawer["section_slug"],
            )
        if not payload:
            return []
        return self._flatten(payload, event_id=event_id, drawer=drawer)

    async def _scrape_league_drawer(
        self,
        api: ESPNGraphQLClient,
        semaphore: asyncio.Semaphore,
        *,
        event_ids: set[str],
        drawer: dict[str, str],
    ) -> tuple[list[dict[str, Any]], bool]:
        async with semaphore:
            await asyncio.sleep(random.uniform(0, _JITTER_SECONDS))
            payload = await fetch_league_drawer_content(
                api, league=self.league, group_id=drawer["group_id"]
            )
        if not payload:
            return [], False
        payload_by_event = split_league_drawer(payload)
        if not payload_by_event:
            return [], True
        return [
            row
            for event_id, event_payload in payload_by_event.items()
            if event_id in event_ids
            for row in self._flatten(event_payload, event_id=event_id, drawer=drawer)
        ], False

    async def _scrape_league_drawers(
        self,
        api: ESPNGraphQLClient,
        semaphore: asyncio.Semaphore,
        *,
        event_ids: set[str],
        drawers: list[dict[str, str]],
    ) -> list[dict[str, Any]]:
        results = await asyncio.gather(
            *(
                self._scrape_league_drawer(api, semaphore, event_ids=event_ids, drawer=drawer)
                for drawer in drawers
            ),
            return_exceptions=True,
        )
        rows: list[dict[str, Any]] = []
        missing: list[str] = []
        for drawer, result in zip(drawers, results, strict=True):
            if isinstance(result, ESPNAuthError):
                raise result
            if isinstance(result, BaseException):
                logger.error(f"espn drawer fetch failed: {result}")
                continue
            drawer_rows, market_missing = result
            rows.extend(drawer_rows)
            if market_missing:
                label = drawer["label_text"]
                missing.append(f"{label} milestones" if label else drawer["group_id"])
        games_with_props = len(
            {row["event_id"] for row in rows if not self._event_live_map.get(row["event_id"])}
        )
        if missing and games_with_props >= _MIN_GAMES_WITH_PROPS_TO_WARN:
            self.missing_markets = missing
            logger.warning(
                f"thescore bet {self.league.upper()}: no pregame odds for {', '.join(missing)}, "
                f"though {games_with_props} games have props. "
                "Its id may have changed: check config/espn_markets.py"
            )
        return rows

    async def _scrape_event(
        self,
        api: ESPNGraphQLClient,
        semaphore: asyncio.Semaphore,
        game: dict[str, Any],
    ) -> list[dict[str, Any]]:
        event_id = game.get("event_id", "")
        sections = await fetch_event_prop_sections(
            api, canonical_url=game.get("canonical_url", ""), league=self.league
        )
        drawer_tasks = []
        seen_group_ids: set[str] = set()
        for section in sections:
            drawers = await fetch_section_drawers(api, section_id=section["section_id"])
            for drawer in drawers:
                if drawer["group_id"] in seen_group_ids:
                    continue
                seen_group_ids.add(drawer["group_id"])
                if canonical_market_for_drawer(drawer) in self.markets:
                    drawer_tasks.append(
                        self._scrape_drawer(api, semaphore, event_id=event_id, drawer=drawer)
                    )
        rows: list[dict[str, Any]] = []
        for result in await asyncio.gather(*drawer_tasks, return_exceptions=True):
            if isinstance(result, ESPNAuthError):
                raise result
            if isinstance(result, Exception):
                logger.error(f"espn drawer fetch failed: {result}")
                continue
            if isinstance(result, list):
                rows.extend(result)
        return rows

    async def scrape(self) -> list[dict[str, Any]]:
        unknown = self.markets - known_markets_for_league(self.league)
        if unknown:
            logger.error(f"Unknown ESPN markets: {sorted(unknown)}")
            return []
        if self._token is None:
            await self.authenticate()

        semaphore = asyncio.Semaphore(self.concurrency)
        all_props: list[dict[str, Any]] = []
        self.block_ledger = BlockLedger()
        self.missing_markets = []

        async with httpx.AsyncClient(
            headers=self._client_headers,
            follow_redirects=True,
            timeout=15.0,
            event_hooks={"response": [self.block_ledger.record]},
        ) as client:
            api = ESPNGraphQLClient(client, self._install_id or "", self._token or "")
            games = await self._resolve_games(api)
            if not games:
                logger.debug("No ESPN games available to scrape.")
                return []

            drawers = league_drawers(self.league, self.markets)
            league_ids = {game["event_id"] for game in games if game["event_id"]} if drawers else set()
            tasks = [
                self._scrape_event(api, semaphore, game)
                for game in games
                if game["event_id"] not in league_ids
            ]
            if league_ids:
                tasks.append(
                    self._scrape_league_drawers(
                        api, semaphore, event_ids=league_ids, drawers=drawers
                    )
                )
            results = await asyncio.gather(*tasks, return_exceptions=True)

        for result in results:
            if isinstance(result, ESPNAuthError):
                raise result
            if isinstance(result, Exception):
                logger.error(f"espn scrape failed: {result}")
                continue
            if not isinstance(result, list):
                continue
            for row in result:
                row["league"] = self.league.upper()
                event_id = str(row.get("event_id", ""))
                event_start = self._event_start_map.get(event_id, "")
                if event_start:
                    row["event_start"] = event_start
                game = self._event_game_map.get(event_id, "")
                if game:
                    row["game"] = game
                if self._event_live_map.get(event_id):
                    row["is_live"] = True
                all_props.append(row)

        logger.debug(
            f"fetched {len(all_props)} espn props "
            f"({count_espn_line_rows(all_props)} O/U lines) from {len(games)} games"
        )
        return all_props


ESPN_MASTER_BOARD_PATH = "data/processed/espn_master_board.json"


async def run_espn_scrape(
    output_path: str = ESPN_MASTER_BOARD_PATH,
    *,
    markets: list[str] | None = None,
    league: str,
    game_urls: list[str] | None = None,
) -> int:
    """Scrape ESPN and persist the master board; return grouped prop count."""
    engine = ESPNEngine(markets=markets, league=league, game_urls=game_urls)
    props = await engine.run(output_path)
    if not props:
        raise RuntimeError(
            "espn scrape returned no props — check slate, auth, or section/drawer ids"
        )
    logger.success(
        f"espn scrape: saved {len(props)} props "
        f"({count_espn_line_rows(props)} O/U lines) to {output_path}"
    )
    return len(props)


async def main(
    markets: list[str] | None = None,
    league: str = DEFAULT_LEAGUE,
) -> None:
    """Scrape ESPN props and persist the master board.

    ``DEFAULT_LEAGUE`` is the single in-season convenience default for the direct-run
    CLI only (decision 8); the pipeline always passes ``league`` explicitly.
    """
    await run_espn_scrape(markets=markets, league=league)


if __name__ == "__main__":
    asyncio.run(main())
