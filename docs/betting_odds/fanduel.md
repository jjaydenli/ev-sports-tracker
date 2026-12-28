# FanDuel (sportsbook) — API discovery and event IDs

FanDuel does not publish a supported odds API. This repo uses the same JSON endpoints as the sportsbook web app (captured 2026-05-25 via `sbapi.nj.sportsbook.fanduel.com`).

## API hosts

| Host | Role |
|------|------|
| `https://sbapi.{state}.sportsbook.fanduel.com` | Primary JSON API (state-specific) |
| `https://sportsbook.fanduel.com` | Human UI; `Referer` for requests |

Default automation host: **NJ** (`FD_SPORTSBOOK_API_HOST`). Other states (`pa`, `il`, `co`, `in`, …) use the same path layout; pick the host that matches where you can access the book.

Public query param `_ak` (web client key): `FD_API_KEY` in env, default `FhMFpcPWXMeyZxOx`.

## Headers

Configured in [`backend/config/api_headers.py`](../../backend/config/api_headers.py) as `FD_BASE_HEADERS`:

- `User-Agent` — desktop Chrome
- `Accept: application/json`
- `Referer: https://sportsbook.fanduel.com/`

No bearer token observed for read-only league/event JSON (unlike Betr). Geo/state gating is enforced by **which sbapi host** you call.

## Event discovery (increment 1)

### League slate — `content-managed-page`

**URL pattern:**

```
GET {FD_SPORTSBOOK_API_HOST}/api/content-managed-page
  ?currencyCode=USD
  &exchangeLocale=en_US
  &includePrices=true
  &language=en
  &regionCode=NAMERICA
  &_ak={FD_API_KEY}
  &page=CUSTOM
  &customPageId=nba
```

**Builder:** [`build_content_managed_page_url`](../../backend/config/fd_competitions.py)

**Response shape:**

- `layout` — page tabs (not used for ID discovery)
- `attachments.events` — dict keyed by `eventId` string
- `attachments.competitions` — e.g. `10547864` = NBA, `12739957` = NBA Futures
- `attachments.markets` — markets for events on the page (large; trimmed in fixtures)

**Event ID field:** `attachments.events[<id>].eventId` (dict key usually matches).

**Scrapable games filter** (no `NOT_STARTED` on slate):

1. `competitionId == 10547864` (NBA main competition, not futures)
2. `name` matches `Team @ Team` (`\s@\s`) to drop Draft / Awards / Futures titles on the same page

Parser: [`extract_event_ids`](../../backend/config/fd_competitions.py) · live fetch: [`fetch_league_event_ids`](../../backend/scrapers/sportsbooks/fd/fd_api.py)

**Probe:**

```bash
cd backend && python -m scripts.probe_fd_events --league nba
```

### Human URL override

Event pages end with the numeric id, e.g.:

`https://sportsbook.fanduel.com/basketball/nba/san-antonio-spurs-@-oklahoma-city-thunder-35639109`

Regex: trailing `-{eventId}` — [`parse_event_id_from_url`](../../backend/config/fd_competitions.py).

## Per-event markets (increment 2) + EV (increment 3)

**Endpoint:** `GET /api/event-page` with `eventId` and `tab`.

**Builder:** [`build_event_page_url`](../../backend/config/fd_competitions.py)

**Event-level fields** (event-page only): `inPlay`, `primaryMarketId`, `openDate`. `flatten_event_page_response(is_live=)` returns nothing when the page's `inPlay` differs from the state the engine expected (a game tipping off between slate and page fetch).

### Live NBA (`FD_LIVE_TAB_MARKETS_BY_LEAGUE`)

- **Discovery:** slate `attachments.events` has no `inPlay`, but `attachments.markets[*].inPlay` is true on every market of a live event (suspended ones included). `extract_live_event_ids` = `extract_event_ids` ∩ events with any in-play market. The competition filter matters: simulated games (competition `12687908`) are in play too.
- **Tabs differ by state.** On a live event, `same-game-parlay-` carries only game markets and the per-stat tabs are gone. Single stats move to `live-sgp`; combos stay on `player-combos`. Pregame, `live-sgp` holds game lines only. Live steals and blocks: not probed yet.
- **Live O/U is main line only** (2 runners, no `ALT_`). Non-`OPEN` markets are skipped, live and pregame: suspended markets keep priced `ACTIVE` runners, but the price isn't real.
- **Routing (`fd_engine`):** live events take live tabs only and their rows get `is_live`; pregame events take the pregame tabs; `live_only` skips pregame events. Explicit `event_ids` have no slate, so they stay pregame-only. A league with no registry entry (MLB) is skipped under `--live-only` (`no_live_support`).

### Market catalog

Source of truth: [`backend/config/fd_markets.py`](../../backend/config/fd_markets.py). Canonical keys match `market_maps.py` / Betr / DK.

#### Pregame NBA scrape (`FD_PREGAME_TAB_MARKETS_BY_LEAGUE`)

Three page requests per game. `pipeline_runner` and `fd_engine` scrape every market below unless you pass a custom `markets=` list. O/U and milestone rows of a market both come from its one tab:

| Canonical | Tab | O/U `marketType` (alt adds `ALT_`) | Milestone `marketType` |
|-----------|-----|-------------------------------------|-----------------|
| `points` | `same-game-parlay-` | `PLAYER_*_TOTAL_POINTS` | `TO_SCORE_N+_POINTS` |
| `rebounds` | `same-game-parlay-` | `PLAYER_*_TOTAL_REBOUNDS` | `TO_RECORD_N+_REBOUNDS` |
| `assists` | `same-game-parlay-` | `PLAYER_*_TOTAL_ASSISTS` | `TO_RECORD_N+_ASSISTS` |
| `threes` | `same-game-parlay-` | `PLAYER_*_TOTAL_MADE_3_POINT_FIELD_GOALS` | `N+_MADE_THREES` |
| `pts+reb` | `player-combos` | `PLAYER_*_TOTAL_POINTS_+_REBOUNDS` (also `PTS_+_REB`) | `TO_RECORD_N+_PTS_+_REB` |
| `pts+ast` | `player-combos` | `PLAYER_*_TOTAL_POINTS_+_ASSISTS` (`PTS_+_AST`) | `TO_RECORD_N+_PTS_+_AST` |
| `pra` | `player-combos` | `PLAYER_*_TOTAL_POINTS_+_REB_+_AST` (`PTS_+_REB_+_AST`) | `TO_RECORD_N+_PTS_+_REB_+_AST` |
| `reb+ast` | `player-combos` | `PLAYER_*_TOTAL_REBOUNDS_+_ASSISTS` (`REB_+_AST`) | `TO_RECORD_N+_REB_+_AST` |
| `steals` | `player-defense` | `PLAYER_*_TOTAL_STEALS` | `TO_RECORD_N+_STEALS` |
| `blocks` | `player-defense` | `PLAYER_*_TOTAL_BLOCKS` | `TO_RECORD_N+_BLOCKS` |

The parlay tab also carries the combo O/Us but not their milestones, and it lacks a few single-stat O/Us the per-stat tabs have (4 of 165 on 8 games, 2026-12-22). `fd_engine.scrape_targets_for_markets` gives each tab its own markets and `flatten_event_page_response` drops the rest: one market read from two tabs would collide in the ladder.

Parser: `parse_player_ou_market_type`, regex `^PLAYER_[A-Z]_(ALT_)?TOTAL_(?P<stat>.+)$` with suffix → canonical via `_STAT_SUFFIX_TO_CANONICAL_NBA`. The player name comes from the runner (`Shai Gilgeous-Alexander Over`): FanDuel shortens it in some market names (`S Gilgeous-Alexander - Pts + Reb + Ast`).

#### On the board but not scraped (sharp / EV)

Present on pregame event-page JSON but **ignored** by `flatten_event_page_response`:

| Family | Example `marketType` | Notes |
|--------|-------------------|--------|
| Double / triple | `TO_RECORD_A_DOUBLE-DOUBLE`, triple-double variants | No canonical market |
| First quarter | `PLAYER_*_1ST_QUARTER_POINTS`, `1ST_QUARTER_-_TO_SCORE_N+_POINTS` | No first-half player props posted (2026-12-22) |
| Game lines | `MONEY_LINE`, `TOTAL_POINTS_(OVER/UNDER)`, spreads | |
| Steals + blocks combo | none | **Not listed** by FanDuel (2026-12-22) |

#### Alternate lines

- Main: `PLAYER_{A–Z}_TOTAL_{STAT}` — one primary line per player (`is_main_line=True` in flatten).
- Alt: `PLAYER_{A–Z}_ALT_TOTAL_{STAT}`: 1-point ladder steps; none posted on 8 pregame games (2026-12-22); grouped under one master-board prop per player + canonical market (`group_fd_line_rows`).

### Pipeline flow

The league page goes first; no games means no further request. Requests are not retried. A failed event page is logged with its league, event and tab, and the other pages' rows are kept. No props and any failed request reports `failed`, not `no_events` (rule: [draftkings.md](draftkings.md) § *Scrape performance and rate limits*).

1. **Fixture / live fetch:** `GET /api/event-page` → e.g. `fd_event_36457683_same_game_parlay.json`.
2. **Flatten:** `flatten_event_page_response`: main + alt O/U and milestone rows → grouped props, held in memory.
3. **EV:** `fd_normalized.json` → `resolve_multi_book_sharp_quote` — FD prices the Betr line in the same order as every sharp book ([draftkings.md](draftkings.md) § *Line alignment*) and enters the average with weight `SHARP_BOOK_WEIGHTS_FD` (default 1.0). `pipeline_runner` scrapes Betr + DK + FD in parallel; use `--skip-fd` / `--skip-dk` to reuse existing normalized boards.

```bash
cd backend && python -m core.pipeline_runner
cd backend && python -m core.pipeline_runner --skip-scrape   # reuse boards
cd backend && python -m core.pipeline_runner --skip-fd       # omit FD scrape; reuse fd_normalized.json
```

## NBA constants (verified 2026-05-25)

| Key | Value |
|-----|-------|
| `customPageId` | `nba` |
| `competitionId` (NBA) | `10547864` |
| `eventTypeId` (basketball) | `7522` |
| Example event id | `35639109` (Spurs @ Thunder) |

## Incremental verification (build one layer, test before next)

| Step | What | Command |
|------|------|---------|
| 1 | URL builders (offline) | `cd backend && pytest tests/unit/test_fd_event_discovery.py::test_build_content_managed_page_url_includes_nba_page -q` |
| 2 | Fixture parse / `extract_event_ids` | `pytest tests/unit/test_fd_event_discovery.py::test_extract_event_ids_returns_matchups_only -q` |
| 3 | Mocked `fetch_league_event_ids` | `pytest tests/unit/test_fd_event_discovery.py::test_fetch_league_event_ids -q` |
| 4 | Live slate (network) | `python -m scripts.probe_fd_events --league nba` |
| 5 | URL parse smoke | `python -m scripts.probe_fd_events --game-url 'https://sportsbook.fanduel.com/basketball/nba/...-35639109' --event-id 35639109` |
| 6 | Full suite | `cd backend && pytest -q` |

Do not add `fd_engine` / flatten until step 4 matches the browser slate.

## Fixtures

- [`backend/tests/fixtures/fd_league_nba_events.json`](../../backend/tests/fixtures/fd_league_nba_events.json) — redacted league page (6 events, 5 sample markets)
- [`backend/tests/fixtures/fd_event_35639109_player_points.json`](../../backend/tests/fixtures/fd_event_35639109_player_points.json) — redacted event-page (`player-points` tab)
- [`backend/tests/fixtures/fd_event_35639109_player_rebounds.json`](../../backend/tests/fixtures/fd_event_35639109_player_rebounds.json) — `player-rebounds` tab
- [`backend/tests/fixtures/fd_event_35639109_player_assists.json`](../../backend/tests/fixtures/fd_event_35639109_player_assists.json) — `player-assists` tab
- [`backend/tests/fixtures/fd_league_nba_live.json`](../../backend/tests/fixtures/fd_league_nba_live.json) — 2026-11-01 slate with 2 live games (`36257605`, `36257607`), simulated in-play games and futures; first market per event
- `fd_event_36257605_live_sgp.json`, `fd_event_36257605_player_combos.json`, `fd_event_36257605_live_sgp_unpriced.json` — live LAC@GS pages (suspended markets kept; the unpriced runner is a separate snapshot)
- `fd_event_36457683_same_game_parlay.json`, `fd_event_36457684_player_combos.json`, `fd_event_36457683_player_defense.json`: 2026-12-22 pregame pages, one per tab the scraper reads, trimmed to a few markets

## EV pipeline

Multi-book with DraftKings: `compare_betr_vs_draftkings(..., fanduel_props=)`. Output rows include `sharp_books`, `fd_over_odds`, `fd_under_odds`, `line_source` (`multi_book_consensus`, `fd_exact`, `fd_alt`, `fd_interpolated`, …).
