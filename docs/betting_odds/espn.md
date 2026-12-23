# ESPN / TheScore Bet (ESPN BET) — API shape and EV hooks

The product is **TheScore Bet / ESPN BET**; code identifiers use **`espn`** (`espn_api.py`,
`espn_engine.py`, `espn_auth.py`, `espn_parser.py`, platform key `espn`).

## Status

**Validated live 2026-06-22**; token mint revalidated 2026-12-11 (app version `26.24.0`). The real API is **GraphQL persisted
queries (GET)** — not the FanDuel/DK REST shape the original scaffold assumed. Scrape → parse →
normalize → board-visible on `espn_normalized.json` /
`unified_master_board.json`. O/U player props plus milestone rungs (`line_kind: milestone`,
line = N − 0.5). No props and any failed request reports `failed`, not `no_events`, as for every
book ([draftkings.md](draftkings.md) § *Scrape performance and rate limits*). So does a games
reply with no section: an unknown Lines section id answers HTTP 200 with
`competitionSection: null`, while a league with no games still returns its section (2026-12-23).

## Transport — GraphQL persisted queries (GET)

The client sends only `operationName` + `variables` + an `extensions` blob carrying the query's
`sha256Hash`; the query body is server-side and **rotates with the app version**.

```
GET {host}/graphql/persisted_queries/<sha256Hash>?operationName=<Op>&variables=<json>&extensions=<persistedQuery json>
```

| Env | Role |
|-----|------|
| `ESPN_SPORTSBOOK_API_HOST` | Base host (default `https://sportsbook.us-default.thescore.bet`) |
| `ESPN_APP_VERSION` | Pinned version, sent only when version discovery fails (default in `config/espn_queries.py`) |
| `ESPN_ORIGIN` / `ESPN_REFERER` | `https://sportsbook.thescore.bet` |
| `ESPN_INSTALL_ID` | Optional pinned install id (else generated + cached) |

Hashes + `extensions` template: [`config/espn_queries.py`](../../backend/config/espn_queries.py).
Client headers + `build_espn_headers()`: [`config/api_headers.py`](../../backend/config/api_headers.py).

**Minimum app version.** theScore's Cloudflare edge challenges (403, `cf-mitigated: challenge`)
any `Startup` or read whose `x-app-version` is below its minimum; the minimum moves with each web
build. **Version discovery** (`espn_auth.discover_app_version`) reads the live version once per run
from the homepage's `/_next/static/chunks/pages/index-*.js` chunk
(`NEXT_PUBLIC_PACKAGE_JSON_VERSION:"<x.y.z>"`) and sends it on the mint and every read; the
pinned `ESPN_APP_VERSION` is used only when discovery fails. Log lines:

| WARNING | Meaning |
|---|---|
| `theScore Bet app version <live> live, pinned <pin>: bump ESPN_APP_VERSION` | Discovery works; the pin is stale. Bump it and check the hashes |
| `theScore Bet version discovery failed (<step>): using pinned <pin>` | The bundle layout changed or the homepage is blocked |
| `espn Startup challenged by Cloudflare: app version <v> ...` | The version sent is below the minimum |
| `thescore bet NBA: no pregame odds for <markets>, though <n> games have props ...` | A league-wide `groupId` answers with no market for any game while 2+ pregame games have props. Compare the ids in `config/espn_markets.py` with the drawers an `EventSection` lists. The scheduled run's summary names the markets too |

**Rotation recipe.** Hashes are not discovered; a stale hash past Cloudflare returns GraphQL
errors. Both come from the public web bundle, no DevTools needed:

1. Fetch `https://sportsbook.thescore.bet/` and note the `/_next/static/chunks/pages/index-*.js`
   chunk it loads.
2. Version: that chunk's `NEXT_PUBLIC_PACKAGE_JSON_VERSION:"<x.y.z>"` becomes `ESPN_APP_VERSION`.
3. Hashes: the same chunk embeds an `{operationName: hash}` JSON manifest. Read each op in
   `ESPN_PERSISTED_QUERIES`, e.g. `grep -oE '"Startup":"[0-9a-f]{64}"' index-*.js`.
4. Update both in `config/espn_queries.py`, then run `./ev --books espn --scrape-only`.

## Auth — anonymous JWE (no login)

Reads carry `x-anonymous-authorization: Bearer <JWE>`. The token is minted by the **`Startup`**
persisted-query op (GET, **no** bearer) → `data.startup.anonymousToken`. `connectToken` and
`x-install-id` are client-generated random 23-char `[a-z0-9]` ids the server accepts as-is, so the
flow is fully programmatic with **zero stored secrets** (a static `ESPN_ANON_TOKEN` stays rejected).

The token is an **encrypted** JWE (`alg:RSA-OAEP`) with no readable `exp`, so it cannot be
introspected like Betr's JWT. `ensure_espn_token()` ([`espn_auth.py`](../../backend/scrapers/sportsbooks/espn_auth.py))
caches `(install_id, anonymous_token)` in `data/processed/.espn_token_cache.json` (gitignored),
reuses it across runs with a **stable** install id, and re-mints on the run's first **401/403**,
then retries. The token cannot be checked locally, so the reply after that fresh mint decides:
**401** (`UNAUTHENTICATED`, what a corrupted token gets) means the token is the problem; **403** or
any **429** means theScore is blocking us. Either way the client sends nothing more that run and
keeps the rows it has. Cloudflare (`__cf_bm` / `_cfuvid`) is passed by plain `httpx` with the
client-parity headers; escalate only if it actually blocks (decision 6).

## Read chain (per league)

`CompetitionPage` (`canonicalUrl` → sections) → `CompetitionPageSectionLinesTabNode`
(Lines section → games, `StandardEvent:<uuid>`; root `data.competitionSection` since the
2026-12-07 hash refresh, `data.node` before) → `EventPage` (`canonicalUrl` → prop sections,
slugs per league in `ESPN_PROP_SECTION_SLUGS_BY_LEAGUE`) → `EventSection` (→ drawer stubs) → `EventDrawerContent`
(→ the O/U leaf). **Player props are two hops below the event.**

**One request per drawer for the whole league, pregame and live:** `CompetitionDrawerContent` takes sport,
organization and competition slugs plus a `groupId` (`sectionSlug` is required but ignored) and
returns that drawer for every posted game, so `EventPage`, `EventSection` and `EventDrawerContent`
are skipped. An O/U card names its game in `fallbackEvent.id`, a milestone table in the first part
of each `rowId`; a `groupId` with no market returns `competitionDrawer: null` plus an error. It
needs the league's milestone `groupId`s in `ESPN_MILESTONE_GROUP_IDS_BY_LEAGUE` (NBA only so far).
Leagues without those ids (MLB) still walk the per-game chain. Live odds matched the per-game
chain on 2026-12-17 (288 of 290 rows; 2 odds moved between fetches). GraphQL batching is
off (`400 BATCHING_NOT_ENABLED`).

O/U drawers carry **literal** `groupId`s (`Hits(O/U)`, `Points(O/U)`, …: `ESPN_OU_GROUP_TO_MARKET`);
UUID-`groupId` drawers are the N+ milestone boards, routed by label (`ESPN_MILESTONE_LABEL_TO_MARKET`).
A groupId listed in two sections (NBA `Steals + Blocks`) is fetched once per event. NBA milestone
drawers repeat each selection in a `markets[]` card and a `rows[]` card (abbreviated names);
the flatten keeps the first copy by selection id.

### O/U leaf shape

```
data.eventDrawer.drawerChildren[].marketplaceShelfChildren[].markets[]
market:    { id, name:"<Player> Total <Stat>", type:"TOTAL", selections:[…] }
selection: { type:"OVER"/"UNDER", odds.formattedOdds:"-155", points.decimalPoints:4.5 }
```

American odds = `selection.odds.formattedOdds` (parsed by `_parse_odds` in `espn_api.py`); `"Even"` (case-insensitive) → `+100` — without this, even-money sides fail `int()` and the O/U row is dropped. Line = `selection.points.decimalPoints` (**nested**,
not a scalar); over/under = `selection.type`. Player name from `market.name` (`"<Player> Total …"`).
Traversal helpers: [`config/espn_competitions.py`](../../backend/config/espn_competitions.py);
group-id → canonical: [`config/espn_markets.py`](../../backend/config/espn_markets.py).

## Leagues

| League | Slate config | Markets |
|--------|--------------|---------|
| **MLB** (shipped) | `ESPN_LEAGUE_SLATES["mlb"]` (canonicalUrl + Lines section id) | pitching_strikeouts, hits, total_bases, rbi, home_runs (O/U) |
| **WNBA** (not registered) | none until its canonicalUrl and section id are captured; reads `skipped`/`not_configured` | none |
| **NBA** (shipped) | `ESPN_LEAGUE_SLATES["nba"]` | points, rebounds, assists, threes, pra, pts+reb, pts+ast, reb+ast (O/U + milestones); steals, blocks, stl+blk (milestones). Live O/U drawers vary by game |

**Adding a league:** a slate entry, its markets, and its milestone `groupId`s in
`ESPN_MILESTONE_GROUP_IDS_BY_LEAGUE` (read from one game's `EventSection` drawer stubs). Without
the ids the league falls back to the per-game chain, about 3x slower on a full NBA slate
(2026-12-17: 15 s and 259 requests against 4.5 s and 20). Before shipping, compare league-wide
rows to per-game rows on one live slate. `test_every_league_with_markets_is_fetched_league_wide`
fails until the ids are in, or the league is allowlisted with a reason.

## Probe (live)

```bash
cd backend && python -m scripts.probe_espn_events --league mlb
```

Mints the JWE, walks the read chain, and prints flattened O/U rows.

## Pipeline

```bash
./ev --books espn --leagues mlb          # ESPN-only partial scrape
./ev --leagues mlb                       # full run incl. ESPN when in BOOK_SOURCES
```

Registry: `config/pipeline_sources.py` (`BOOK_SOURCES`, `BOOK_TO_PLATFORM`).

## EV / consensus

- Normalized rows: `espn_normalized.json` → `load_comparison_inputs` / `active_sources` on partial runs.
- **Resolution and average:** same order as every sharp book ([draftkings.md](draftkings.md)
  § *Line alignment*), as `espn_exact` / `espn_alt` / `espn_interpolated` or `milestone_*`; its
  weight in the average is `SHARP_BOOK_WEIGHTS_ESPN` (default `1.0`, `config/settings.py`).

## Fixtures (offline tests)

Trimmed GraphQL captures under `tests/fixtures/`:
`espn_lines_games.json` (NBA, 2026-12-08), `espn_event_page.json`, `espn_event_section_{pitcher,batter}.json`,
`espn_drawer_{pitcher_strikeouts,batter_hits}.json`, `espn_nba_*.json`.
