"""Per-source league scrapes for the pipeline (in-memory, no disk writes)."""

from __future__ import annotations

from loguru import logger

from config.dk_subcategories import (
    DK_LEAGUE_SLATES,
    subcategories_for_league,
)
from config.fd_competitions import FD_LEAGUE_SLATES
from config.fd_markets import live_tab_markets_for_league
from config.pipeline_sources import dk_league_key, normalize_league
from config.tsb_competitions import TSB_LEAGUE_SLATES
from core.scrape_result import ScrapeResult
from scrapers.dfs.betr.betr_engine import BetrEngine
from scrapers.sportsbooks.dk.dk_engine import DraftKingsEngine
from scrapers.sportsbooks.fd.fd_engine import FanDuelEngine
from scrapers.sportsbooks.tsb.tsb_engine import TSBEngine


def _only_live(props: list[dict]) -> list[dict]:
    return [prop for prop in props if prop.get("is_live")]


async def scrape_betr_league(league: str, *, live_only: bool = False) -> ScrapeResult:
    """Fetch Betr raw props for one league without persisting."""
    league_key = normalize_league(league)
    try:
        engine = BetrEngine(league=league_key)
        if not await engine.authenticate():
            return ScrapeResult(
                source="betr",
                league=league_key,
                status="failed",
                error="missing or invalid Betr bearer token",
            )
        props = await engine.scrape()
        if live_only:
            props = _only_live(props)
        if not props:
            return ScrapeResult(
                source="betr",
                league=league_key,
                status="no_events",
                prop_count=0,
            )
        return ScrapeResult(
            source="betr",
            league=league_key,
            status="ok",
            prop_count=len(props),
            props=props,
        )
    except Exception as exc:
        return ScrapeResult(
            source="betr",
            league=league_key,
            status="failed",
            error=str(exc),
        )


async def _scrape_book(
    source: str,
    league_key: str,
    engine: DraftKingsEngine | FanDuelEngine | TSBEngine,
) -> ScrapeResult:
    result = ScrapeResult(source=source, league=league_key, status="no_events")
    try:
        result.props = await engine.scrape()
    except Exception as exc:
        result.status = "failed"
        result.error = f"{type(exc).__name__}: {exc}"
    ledger = engine.block_ledger
    result.prop_count = len(result.props)
    result.requests = ledger.requests
    result.blocked_requests = ledger.blocked
    if ledger.failed:
        logger.warning(f"{result.coverage_key}: {ledger.failure_summary}")
    if result.props:
        result.status = "ok"
    elif ledger.failed:
        result.status = "failed"
        result.error = result.error or ledger.failure_summary
        result.reason = "blocked" if ledger.blocked else None
    return result


def _skipped(source: str, league_key: str, reason: str) -> ScrapeResult:
    return ScrapeResult(source=source, league=league_key, status="skipped", reason=reason)


async def scrape_dk_league(league: str, *, live_only: bool = False) -> ScrapeResult:
    """Fetch DraftKings raw props for one league without persisting."""
    league_key = normalize_league(league)
    dk_slate = dk_league_key(league_key)
    if (
        dk_slate not in DK_LEAGUE_SLATES
        or not subcategories_for_league(dk_slate).pregame.configured_ou
    ):
        return _skipped("dk", league_key, "not_configured")
    return await _scrape_book(
        "dk", league_key, DraftKingsEngine(league=dk_slate, live_only=live_only)
    )


async def scrape_fd_league(league: str, *, live_only: bool = False) -> ScrapeResult:
    """Fetch FanDuel raw props for one league without persisting."""
    league_key = normalize_league(league)
    fd_slate = league_key.lower()
    if live_only and not live_tab_markets_for_league(fd_slate):
        # No in-play tabs for this league, and live Betr props only match live rows.
        return _skipped("fd", league_key, "no_live_support")
    if fd_slate not in FD_LEAGUE_SLATES:
        return _skipped("fd", league_key, "not_configured")
    return await _scrape_book(
        "fd", league_key, FanDuelEngine(league=fd_slate, live_only=live_only)
    )


async def scrape_tsb_league(league: str, *, live_only: bool = False) -> ScrapeResult:
    """Fetch theScore Bet raw props for one league without persisting."""
    league_key = normalize_league(league)
    tsb_slate = league_key.lower()
    if tsb_slate not in TSB_LEAGUE_SLATES:
        return _skipped("tsb", league_key, "not_configured")
    engine = TSBEngine(league=tsb_slate, live_only=live_only)
    result = await _scrape_book("tsb", league_key, engine)
    result.missing_markets = engine.missing_markets
    return result


async def scrape_source_league(
    source: str, league: str, *, live_only: bool = False
) -> ScrapeResult:
    """Dispatch a pipeline source key to its league scraper."""
    if source == "betr":
        return await scrape_betr_league(league, live_only=live_only)
    if source == "dk":
        return await scrape_dk_league(league, live_only=live_only)
    if source == "fd":
        return await scrape_fd_league(league, live_only=live_only)
    if source == "tsb":
        return await scrape_tsb_league(league, live_only=live_only)
    raise ValueError(f"unknown pipeline source: {source}")
