import json
import re
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from loguru import logger

from config.api_headers import ESPN_ORIGIN
from config.dk_subcategories import (
    DK_LEAGUE_SLATES,
    DK_NBA_PREGAME_STAT_CATEGORIES,
    build_league_events_url,
    subcategories_for_league,
    subcategory_market_labels,
)
from config.espn_queries import ESPN_APP_VERSION
from core import pipeline_scrape
from core.pipeline_runner import main
from core.pipeline_scrape import scrape_betr_league
from scrapers.sportsbooks import espn_auth
from scrapers.sportsbooks.block_ledger import BlockLedger
from tests.unit.test_espn_engine import (
    ASSISTS_OU_GROUP_ID,
    NBA_LEAGUE_DRAWERS,
    _league_drawer_transport,
    _refusing_transport,
    _use_transport,
    nba_handler,
)

LIVE_PROP = {"player": "A", "is_live": True}
MIXED_PROPS = [
    LIVE_PROP,
    {"player": "B", "is_live": False},
    {"player": "C"},
]


class _FakeBetrEngine:
    def __init__(self, league):
        pass

    async def authenticate(self):
        return "token"

    async def scrape(self):
        return list(MIXED_PROPS)


class _FlagReportingEngine:
    """Shows whether live_only arrived. test_dk_engine and test_espn_engine cover the filtering."""

    def __init__(self, league, live_only=False):
        self.live_only = live_only
        self.block_ledger = BlockLedger()
        self.missing_markets: list[str] = []

    async def scrape(self):
        return [LIVE_PROP] if self.live_only else list(MIXED_PROPS)


def _no_fanduel(*_args, **_kwargs):
    raise AssertionError("FanDuel engine must not be built in live-only mode")


@patch("core.pipeline_runner._preflight_betr_auth")
def test_cli_live_only_reaches_every_source(_mock_preflight, monkeypatch, tmp_path):
    """Drives the flag from argv through the real wrappers; only the engines are faked."""
    monkeypatch.setattr(pipeline_scrape, "BetrEngine", _FakeBetrEngine)
    monkeypatch.setattr(pipeline_scrape, "DraftKingsEngine", _FlagReportingEngine)
    monkeypatch.setattr(pipeline_scrape, "ESPNEngine", _FlagReportingEngine)
    monkeypatch.setattr(pipeline_scrape, "FanDuelEngine", _no_fanduel)

    with pytest.raises(SystemExit) as exc:
        main(["--live-only", "--scrape-only", "--mlb", "--data-dir", str(tmp_path)])

    assert exc.value.code == 0
    sources = json.loads((tmp_path / "scrape_coverage.json").read_text(encoding="utf-8"))["sources"]
    assert {key: sources[f"{key}:MLB"]["prop_count"] for key in ("betr", "dk", "espn")} == {
        "betr": 1,
        "dk": 1,
        "espn": 1,
    }
    assert (sources["fd:MLB"]["status"], sources["fd:MLB"]["reason"]) == (
        "skipped",
        "no_live_support",
    )


@pytest.mark.asyncio
async def test_fd_live_only_nba_hands_flag_to_engine(monkeypatch):
    """NBA has FanDuel live tabs, so live_only must reach the engine, not skip FanDuel.

    Oracle: the is_live flags on MIXED_PROPS. Without the flag the fake returns the
    pregame rows too.
    """
    monkeypatch.setattr(pipeline_scrape, "FanDuelEngine", _FlagReportingEngine)

    result = await pipeline_scrape.scrape_fd_league("nba", live_only=True)

    assert (result.status, result.props) == ("ok", [LIVE_PROP])


def _betr_transport(monkeypatch, handler) -> None:
    async def fake_token():
        return "token"

    async def no_sleep(_delay):
        return None

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "scrapers.dfs.betr.betr_engine.httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setattr("scrapers.dfs.betr.betr_engine.ensure_betr_token", fake_token)
    monkeypatch.setattr("scrapers.dfs.betr.betr_api.asyncio.sleep", no_sleep)


def _betr_reply(kind: str, request: httpx.Request) -> httpx.Response:
    if kind == "timeout":
        raise httpx.ReadTimeout("timed out", request=request)
    if kind == "graphql_errors":
        body = {
            "errors": [{"message": "Internal server error"}],
            "data": {"getUpcomingEventsV2": None},
        }
        return httpx.Response(200, json=body, request=request)
    return httpx.Response(int(kind), request=request, text="blocked")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["403", "429", "timeout", "graphql_errors"])
async def test_betr_request_failure_reports_failed_not_no_events(monkeypatch, kind):
    _betr_transport(monkeypatch, lambda request: _betr_reply(kind, request))

    result = await scrape_betr_league("nba")

    assert result.status == "failed"
    assert result.error


@pytest.mark.asyncio
async def test_betr_graphql_error_beside_props_stays_ok(monkeypatch):
    body = json.loads(Path("tests/fixtures/betr_wnba_pregame.json").read_text(encoding="utf-8"))
    body["errors"] = [{"message": "Internal server error"}]
    _betr_transport(monkeypatch, lambda request: httpx.Response(200, json=body, request=request))

    result = await scrape_betr_league("wnba")

    assert result.status == "ok", result.error
    assert result.prop_count > 0


_DK_NBA_SLATE = json.loads(
    Path("tests/fixtures/dk_league_nba_events.json").read_text(encoding="utf-8")
)
_DK_POINTS_PAYLOAD = json.loads(
    Path("tests/fixtures/dk_markets_points_34183767.json").read_text(encoding="utf-8")
)


def _dk_league_url(league: str, subcategory_id: str) -> str:
    return str(httpx.URL(build_league_events_url(DK_LEAGUE_SLATES[league]["league_id"], subcategory_id)))


def _dk_slate_url(league: str) -> str:
    return _dk_league_url(league, DK_LEAGUE_SLATES[league]["slate_subcategory_id"])


def _book_transport(monkeypatch, source: str, handler) -> None:
    if source == "espn":
        _use_transport(monkeypatch, handler)
        return

    async def no_sleep(_delay):
        return None

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        f"scrapers.sportsbooks.{source}_engine.httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setattr("scrapers.sportsbooks.dk_api.asyncio.sleep", no_sleep)


def _dk_transport(
    monkeypatch,
    *,
    slate_blocked: bool,
    ok_subcategory: str | None,
    league: str = "nba",
    slate: dict = _DK_NBA_SLATE,
) -> set[str]:
    """Route DK traffic through MockTransport; returns the URLs it answered 403 to."""
    blocked_urls: set[str] = set()
    slate_url = _dk_slate_url(league)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == slate_url and not slate_blocked:
            return httpx.Response(200, json=slate, request=request)
        if ok_subcategory is not None and ok_subcategory in url:
            return httpx.Response(200, json=_DK_POINTS_PAYLOAD, request=request)
        blocked_urls.add(url)
        return httpx.Response(403, request=request, text="blocked")

    _book_transport(monkeypatch, "dk", handler)
    return blocked_urls


@pytest.mark.asyncio
@pytest.mark.parametrize("slate_blocked", [True, False], ids=["slate_blocked", "markets_blocked"])
async def test_dk_fully_blocked_reports_failed_not_no_events(monkeypatch, slate_blocked):
    """A blocked DK scrape must not look like a night with no games."""
    blocked_urls = _dk_transport(monkeypatch, slate_blocked=slate_blocked, ok_subcategory=None)

    result = await pipeline_scrape.scrape_dk_league("nba")

    assert (result.status, result.reason) == ("failed", "blocked")
    assert result.blocked_requests == len(blocked_urls)
    # The slate is the one request that can succeed here.
    assert result.requests == len(blocked_urls) + (0 if slate_blocked else 1)


@pytest.mark.asyncio
async def test_dk_partly_blocked_stays_ok_and_counts_blocks(monkeypatch, warnings):
    points_id = DK_NBA_PREGAME_STAT_CATEGORIES["points"]
    blocked_urls = _dk_transport(monkeypatch, slate_blocked=False, ok_subcategory=points_id)

    result = await pipeline_scrape.scrape_dk_league("nba")

    assert f"dk:NBA: {len(blocked_urls)}/{result.requests} requests failed (403)" in warnings
    assert result.status == "ok"
    assert result.prop_count > 0
    assert 0 < result.blocked_requests == len(blocked_urls) < result.requests


def _requested_tab_ids(tabs) -> set[str]:
    return set(tabs.configured_ou.values()) | {
        sid for market, sid in tabs.configured_milestone.items() if market in tabs.configured_ou
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("league", "slate_fixture", "slate_has_live_game"),
    [("nba", "dk_league_nba_live_events.json", True), ("mlb", "dk_league_mlb_events.json", False)],
)
async def test_dk_requests_are_slate_plus_pregame_tabs_plus_live_tabs(
    monkeypatch, league, slate_fixture, slate_has_live_game
):
    slate = json.loads(Path(f"tests/fixtures/{slate_fixture}").read_text(encoding="utf-8"))
    tab_urls = _dk_transport(
        monkeypatch, slate_blocked=False, ok_subcategory=None, league=league, slate=slate
    )
    subs = subcategories_for_league(league)
    expected_tabs = _requested_tab_ids(subs.pregame) | (
        _requested_tab_ids(subs.live) if slate_has_live_game else set()
    )

    result = await pipeline_scrape.scrape_dk_league(league)

    assert tab_urls == {_dk_league_url(league, tab) for tab in expected_tabs}
    assert result.requests == 1 + len(expected_tabs)


def _espn_lines_without_games() -> dict:
    payload = json.loads(Path("tests/fixtures/espn_lines_games.json").read_text(encoding="utf-8"))
    section = payload["data"]["competitionSection"]
    section["sectionChildren"] = [
        child for child in section["sectionChildren"] if child["__typename"] != "MarketplaceShelf"
    ]
    return payload


def _espn_transport(monkeypatch, *, blocked_status: int | None = None) -> set[str]:
    blocked_urls: set[str] = set()
    empty_lines = _espn_lines_without_games()

    def handler(request: httpx.Request) -> httpx.Response:
        if blocked_status:
            blocked_urls.add(str(request.url))
            return httpx.Response(blocked_status, request=request, text="blocked")
        return httpx.Response(200, json=empty_lines, request=request)

    _use_transport(monkeypatch, handler)
    return blocked_urls


@pytest.mark.asyncio
async def test_espn_blocked_reports_failed_not_no_events(monkeypatch):
    blocked_urls = _espn_transport(monkeypatch, blocked_status=403)

    result = await pipeline_scrape.scrape_espn_league("nba")

    assert (result.status, result.reason) == ("failed", "blocked")
    assert result.blocked_requests == result.requests == len(blocked_urls) > 0


@pytest.mark.asyncio
@pytest.mark.parametrize("refused_read", ["slate", "drawer"])
async def test_espn_rejecting_a_fresh_token_reports_failed_not_no_events(monkeypatch, refused_read):
    if refused_read == "slate":
        _espn_transport(monkeypatch, blocked_status=401)
    else:
        capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
        _refusing_transport(monkeypatch, capture, lambda token, group_id: 401)

    result = await pipeline_scrape.scrape_espn_league("nba")

    assert result.status == "failed"
    assert "token" in result.error


@pytest.mark.asyncio
async def test_espn_coverage_entry_names_the_missing_market(monkeypatch):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    _league_drawer_transport(monkeypatch, capture)

    entry = (await pipeline_scrape.scrape_espn_league("nba")).to_dict()

    assert entry["status"] == "ok"
    assert "Assists milestones" in entry["missing_markets"]
    assert ASSISTS_OU_GROUP_ID not in entry["missing_markets"]


def _fail(kind: str, request: httpx.Request) -> httpx.Response:
    if kind == "no reply":
        raise httpx.ConnectError("", request=request)
    if kind == "JSONDecodeError":
        return httpx.Response(200, request=request, text="<html>")
    return httpx.Response(int(kind), request=request, text="x")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ("fd", "400"),
        ("fd", "no reply"),
        ("fd", "JSONDecodeError"),
        ("dk", "JSONDecodeError"),
        ("espn", "JSONDecodeError"),
    ],
)
async def test_failed_game_list_reports_failed_with_its_cause(monkeypatch, source, kind):
    _book_transport(monkeypatch, source, lambda request: _fail(kind, request))

    result = await pipeline_scrape.scrape_source_league(source, "nba")

    assert (result.status, result.reason) == ("failed", None)
    assert kind in result.error


def _is_game_list(source: str, request: httpx.Request) -> bool:
    if source == "dk":
        return str(request.url) == _dk_slate_url("nba")
    if source == "fd":
        return request.url.params.get("page") == "CUSTOM"
    return request.url.params["operationName"] == "CompetitionPageSectionLinesTabNode"


_GAME_LISTS = {
    "dk": "dk_league_nba_live_events.json",
    "fd": "fd_league_nba_live.json",
    "espn": "espn_lines_games.json",
}


def _names_of_failed_page(source: str, request: httpx.Request) -> set[str]:
    if source == "dk":
        tab = re.search(r"subCategoryId eq '(\d+)'", request.url.params["marketsQuery"]).group(1)
        return {subcategory_market_labels()[tab]}
    if source == "fd":
        return {request.url.params["eventId"], request.url.params["tab"]}
    return {json.loads(request.url.params["variables"])["competitionDrawerInput"]["groupId"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["500", "no reply", "JSONDecodeError"])
@pytest.mark.parametrize("source", ["dk", "fd", "espn"])
async def test_every_prop_page_failing_reports_failed_and_logs_each_page(
    monkeypatch, errors, source, kind
):
    game_list = json.loads(
        Path(f"tests/fixtures/{_GAME_LISTS[source]}").read_text(encoding="utf-8")
    )
    failed_pages: dict[str, set[str]] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if _is_game_list(source, request):
            return httpx.Response(200, json=game_list, request=request)
        failed_pages[str(request.url)] = _names_of_failed_page(source, request)
        return _fail(kind, request)

    _book_transport(monkeypatch, source, handler)

    result = await pipeline_scrape.scrape_source_league(source, "nba")

    assert result.status == "failed"
    pages = len(failed_pages)
    assert result.error == f"{pages}/{pages + 1} requests failed ({kind})"
    unnamed = [
        names
        for names in failed_pages.values()
        if not any(all(name in line for name in {*names, "NBA", kind}) for line in errors)
    ]
    assert unnamed == []


@pytest.mark.asyncio
async def test_mixed_failures_are_counted_by_cause_and_any_block_is_blocked(monkeypatch):
    game_list = json.loads(
        Path(f"tests/fixtures/{_GAME_LISTS['fd']}").read_text(encoding="utf-8")
    )
    pages_by_kind: dict[str, set[str]] = {"403": set(), "no reply": set()}

    def handler(request: httpx.Request) -> httpx.Response:
        if _is_game_list("fd", request):
            return httpx.Response(200, json=game_list, request=request)
        kind = "403" if request.url.params["tab"] == "player-defense" else "no reply"
        pages_by_kind[kind].add(str(request.url))
        return _fail(kind, request)

    _book_transport(monkeypatch, "fd", handler)

    result = await pipeline_scrape.scrape_fd_league("nba")

    blocked, unanswered = len(pages_by_kind["403"]), len(pages_by_kind["no reply"])
    assert 0 < blocked < unanswered
    failed = blocked + unanswered
    assert (result.status, result.reason) == ("failed", "blocked")
    assert result.error == (
        f"{failed}/{failed + 1} requests failed (no reply x{unanswered}, 403 x{blocked})"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("unreadable", ["EventPage", "EventDrawerContent"])
async def test_espn_per_game_league_with_unreadable_pages_reports_failed(monkeypatch, unreadable):
    replies = {
        operation: json.loads(Path(f"tests/fixtures/{name}").read_text(encoding="utf-8"))
        for operation, name in {
            "CompetitionPageSectionLinesTabNode": "espn_lines_games.json",
            "EventPage": "espn_event_page.json",
            "EventSection": "espn_event_section_pitcher.json",
        }.items()
    }
    unreadable_pages: set[str] = set()

    def handler(request: httpx.Request) -> httpx.Response:
        operation = request.url.params["operationName"]
        if operation == unreadable:
            unreadable_pages.add(str(request.url))
            return _fail("JSONDecodeError", request)
        return httpx.Response(200, json=replies[operation], request=request)

    _use_transport(monkeypatch, handler)

    result = await pipeline_scrape.scrape_espn_league("mlb")

    assert unreadable_pages
    assert result.status == "failed"
    assert "JSONDecodeError" in result.error


@pytest.mark.asyncio
async def test_espn_answering_without_a_section_reports_failed(monkeypatch):
    reply = {
        "data": {"competitionSection": None},
        "errors": [
            {
                "message": "section_not_found",
                "locations": [{"line": 1, "column": 641}],
                "path": ["competitionSection"],
                "extensions": {"service": "sportsbook"},
            }
        ],
    }
    _use_transport(monkeypatch, lambda request: httpx.Response(200, json=reply, request=request))

    result = await pipeline_scrape.scrape_espn_league("nba")

    assert (result.status, result.reason, result.requests) == ("failed", None, 1)
    assert "section_not_found" in result.error


def _dk_capture_edited_to_no_events() -> dict:
    slate = json.loads(json.dumps(_DK_NBA_SLATE))
    for key in ("events", "markets", "selections"):
        slate[key] = []
    return slate


def _fd_capture_edited_to_no_events() -> dict:
    payload = json.loads(
        Path("tests/fixtures/fd_league_nba_events.json").read_text(encoding="utf-8")
    )
    payload["attachments"]["events"] = {}
    payload["attachments"]["markets"] = {}
    return payload


def _empty_slate_transport(monkeypatch, source: str) -> None:
    if source == "betr":
        _betr_transport(
            monkeypatch,
            lambda request: httpx.Response(
                200, json={"data": {"getUpcomingEventsV2": []}}, request=request
            ),
        )
        return
    if source == "espn":
        _espn_transport(monkeypatch)
        return
    module, payload = {
        "dk": ("scrapers.sportsbooks.dk_engine", _dk_capture_edited_to_no_events()),
        "fd": ("scrapers.sportsbooks.fd_engine", _fd_capture_edited_to_no_events()),
    }[source]
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        f"{module}.httpx.AsyncClient",
        lambda **kwargs: real_client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json=payload, request=request)
            ),
            **kwargs,
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["betr", "dk", "fd", "espn"])
async def test_empty_slate_is_no_events_and_not_a_warning(monkeypatch, source):
    _empty_slate_transport(monkeypatch, source)
    records: list = []
    sink_id = logger.add(lambda message: records.append(message.record), level="WARNING")
    try:
        result = await pipeline_scrape.scrape_source_league(source, "nba")
    finally:
        logger.remove(sink_id)

    assert result.status == "no_events", result.error
    assert [r["message"] for r in records] == []


@pytest.mark.asyncio
async def test_espn_partly_blocked_scrape_is_ok_and_counts_blocked_requests(monkeypatch):
    capture = json.loads(NBA_LEAGUE_DRAWERS.read_text(encoding="utf-8"))
    _refusing_transport(
        monkeypatch,
        capture,
        lambda token, group_id: None if group_id == ASSISTS_OU_GROUP_ID else 403,
    )

    result = await pipeline_scrape.scrape_espn_league("nba")

    assert result.status == "ok"
    assert result.requests > result.blocked_requests > 0


_ESPN_FIX = Path("tests/fixtures")
_WEB_HOME = (_ESPN_FIX / "espn_web_home.html").read_text(encoding="utf-8")
_WEB_INDEX_CHUNK = (_ESPN_FIX / "espn_web_index_chunk.js").read_text(encoding="utf-8")
_STARTUP_CHALLENGE = (_ESPN_FIX / "espn_startup_challenge.html").read_text(encoding="utf-8")
_STARTUP_OK = json.loads((_ESPN_FIX / "espn_startup_anonymous_token.json").read_text("utf-8"))


def _version_tuple(version: str | None) -> tuple[int, ...]:
    return tuple(int(part) for part in (version or "0").split("."))


def _next_minor(version: str) -> str:
    major, minor, *_ = _version_tuple(version)
    return f"{major}.{minor + 1}.0"


NEWER_THAN_PIN = _next_minor(ESPN_APP_VERSION)


def _espn_edge_transport(
    monkeypatch,
    *,
    minimum_version: str,
    live_version: str,
    home_failure: int | Exception | None = None,
) -> list[httpx.Request]:
    requests: list[httpx.Request] = []
    reads = nba_handler(requests)
    chunk = _WEB_INDEX_CHUNK.replace(
        f'NEXT_PUBLIC_PACKAGE_JSON_VERSION:"{ESPN_APP_VERSION}"',
        f'NEXT_PUBLIC_PACKAGE_JSON_VERSION:"{live_version}"',
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == httpx.URL(ESPN_ORIGIN).host:
            if request.url.path == "/":
                if isinstance(home_failure, Exception):
                    raise home_failure
                return httpx.Response(home_failure or 200, text=_WEB_HOME, request=request)
            if request.url.path.startswith("/_next/static/chunks/pages/index-"):
                return httpx.Response(200, text=chunk, request=request)
            return httpx.Response(404, request=request)
        sent = request.headers.get("x-app-version")
        if _version_tuple(sent) < _version_tuple(minimum_version):
            return httpx.Response(
                403,
                headers={"cf-mitigated": "challenge", "content-type": "text/html"},
                text=_STARTUP_CHALLENGE,
                request=request,
            )
        if request.url.params["operationName"] == "Startup":
            return httpx.Response(200, json=_STARTUP_OK, request=request)
        return reads(request)

    async def minting_ensure(*, client, **_kwargs):
        return "install-1", await espn_auth.mint_anonymous_token("install-1", client=client)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "scrapers.sportsbooks.espn_engine.httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setattr(espn_auth, "_run_app_version", None)
    monkeypatch.setattr("scrapers.sportsbooks.espn_engine.ensure_espn_token", minting_ensure)
    monkeypatch.setattr("scrapers.sportsbooks.espn_api.ensure_espn_token", minting_ensure)
    monkeypatch.setattr("scrapers.sportsbooks.espn_engine._JITTER_SECONDS", 0.0)
    return requests


async def _scrape_espn_nba_capturing_warnings(runs: int = 1):
    records: list = []
    sink_id = logger.add(lambda message: records.append(message.record), level="WARNING")
    try:
        results = [await pipeline_scrape.scrape_espn_league("nba") for _ in range(runs)]
    finally:
        logger.remove(sink_id)
    return results, [r["message"] for r in records if r["level"].name == "WARNING"]


@pytest.mark.asyncio
async def test_espn_sends_discovered_version_and_warns_once_to_bump_the_pin(monkeypatch):
    _espn_edge_transport(monkeypatch, minimum_version=NEWER_THAN_PIN, live_version=NEWER_THAN_PIN)

    results, warnings = await _scrape_espn_nba_capturing_warnings(runs=2)

    for result in results:
        assert (result.status, result.blocked_requests) == ("ok", 0), result.error
        assert result.prop_count > 0
    bump_warnings = [m for m in warnings if "bump ESPN_APP_VERSION" in m]
    assert len(bump_warnings) == 1, warnings
    assert NEWER_THAN_PIN in bump_warnings[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "home_failure",
    [500, httpx.ConnectError("connection refused")],
    ids=["homepage_500", "connect_error"],
)
async def test_espn_discovery_failure_falls_back_to_the_pin(monkeypatch, home_failure):
    _espn_edge_transport(
        monkeypatch,
        minimum_version=ESPN_APP_VERSION,
        live_version=NEWER_THAN_PIN,
        home_failure=home_failure,
    )

    (result,), warnings = await _scrape_espn_nba_capturing_warnings()

    assert result.status == "ok", result.error
    failures = [m for m in warnings if "version discovery failed" in m]
    assert len(failures) == 1, warnings
    assert ESPN_APP_VERSION in failures[0]
