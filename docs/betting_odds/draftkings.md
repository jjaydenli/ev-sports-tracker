# DraftKings (sportsbook) — scrape and line matching

## Subcategory IDs (slate vs prop)

DK reuses ``subCategoryId`` at two scopes (see module docstring in `dk_subcategories.py`):

- **Slate** (`slate_subcategory_id` in `DK_LEAGUE_SLATES`): league page gateway — lists scheduled games.
- **Prop** (values in `DK_NBA_PREGAME_STAT_CATEGORIES` / `DK_MLB_PREGAME_STAT_CATEGORIES`): stat tab — player O/U lines, fetched league-wide, one request per tab.

Event player props are fetched per prop `subCategoryId` in [`backend/config/dk_subcategories.py`](../../backend/config/dk_subcategories.py).

| Canonical market | subCategoryId (NBA, verified; steals, blocks, stl+blk 2026-12-07) |
|------------------|----------------------------|
| points | 12488 |
| rebounds | 12492 |
| assists | 12495 |
| threes | 12497 |
| steals | 13508 |
| blocks | 13780 |
| stl+blk | 13781 |
| pra | 5001 |
| pts+reb | 9976 |
| pts+ast | 9973 |
| reb+ast | 9974 |

**Milestone** (1+/2+/3+, over-only) — `DK_NBA_PREGAME_MILESTONE_STAT_CATEGORIES` (verified 2026-12-07 against DK `market` / `marketType.name`, not assumed sequential):

| Canonical market | subCategoryId (NBA) |
|------------------|----------------------------|
| points | 16477 |
| rebounds | 16479 |
| assists | 16478 |
| threes | 16480 |
| pts+reb | 16482 |
| pts+ast | 16481 |
| reb+ast | 19560 |
| pra | 16483 |
| blocks | 16484 |
| steals | 16485 |
| stl+blk | 20277 |

The `reb+ast` (`19560`) and `stl+blk` (`20277`) milestone ids sit outside the `16477`-`16485` block.

**WNBA pregame O/U** (verified 2026-08-04), `DK_WNBA_PREGAME_STAT_CATEGORIES`. Matches NBA's ids exactly for every market WNBA carries; `steals`/`blocks`/`stl+blk` are confirmed absent from the WNBA board, not just unprobed:

| Canonical market | subCategoryId (WNBA, pregame) |
|------------------|-------------------------------|
| points | 12488 |
| rebounds | 12492 |
| assists | 12495 |
| threes | 12497 |
| pra | 5001 |
| pts+reb | 9976 |
| pts+ast | 9973 |
| reb+ast | 9974 |

**WNBA pregame milestone** (verified 2026-08-04), `DK_WNBA_PREGAME_MILESTONE_STAT_CATEGORIES`. NBA and WNBA share these ids (verified 2026-12-07); NBA adds `blocks` and `steals`:

| Canonical market | subCategoryId (WNBA, pregame) |
|------------------|-------------------------------|
| points | 16477 |
| threes | 16480 |
| rebounds | 16479 |
| assists | 16478 |
| pra | 16483 |
| pts+reb | 16482 |
| pts+ast | 16481 |
| reb+ast | 19560 |

**WNBA live O/U and milestone** (verified 2026-08-04 on an in-progress game), `DK_WNBA_LIVE_STAT_CATEGORIES` / `DK_WNBA_LIVE_MILESTONE_STAT_CATEGORIES`. `reb+ast` O/U wasn't caught live this capture and stays pending:

| Canonical market | subCategoryId (WNBA, live O/U) | subCategoryId (WNBA, live milestone) |
|------------------|--------------------------------|---------------------------------------|
| points | 16413 | 16761 |
| threes | 16416 | 16764 |
| rebounds | 16415 | 16763 |
| assists | 16414 | 16762 |
| pra | 16417 | 16769 |
| pts+reb | 16425 | 16768 |
| pts+ast | 16426 | 16767 |
| reb+ast | pending | 19574 |

**NBA live O/U and milestone** (verified 2026-11-01 on two in-progress games), `DK_NBA_LIVE_STAT_CATEGORIES` / `DK_NBA_LIVE_MILESTONE_STAT_CATEGORIES`. The ids WNBA also carries match, except O/U `reb+ast`. Live O/U posts one line per player; the milestone tabs carry the ladder. `steals`, `blocks` and `stl+blk` O/U are thin: 1 to 3 players, and only on one of the two games. `stl+blk` has no live milestone tab.

| Canonical market | subCategoryId (NBA, live O/U) | subCategoryId (NBA, live milestone) |
|------------------|-------------------------------|--------------------------------------|
| points | 16413 | 16761 |
| threes | 16416 | 16764 |
| rebounds | 16415 | 16763 |
| assists | 16414 | 16762 |
| steals | 16419 | 16765 |
| blocks | 16418 | 16766 |
| pra | 16417 | 16769 |
| pts+reb | 16425 | 16768 |
| pts+ast | 16426 | 16767 |
| reb+ast | 18800 | 19574 |
| stl+blk | 16428 | none |

WNBA `reb+ast` live O/U is likely 18800 too, but stays unwired until a WNBA game confirms it.

**NBA pending markets** (live sweep 2026-11-01, events 34930761 and 34930762). Live ids 16300-16890 and 18700-19800 were swept on both games with `scripts.discover_prop_tabs`. `turnovers`, `fouls`, `fg_attempted`, `fg_made`, `ft_made`, `ft_attempted`, `fantasy_pts` and `3pt_att` did not appear. That rules out those ranges, not every id, and it says nothing about pregame. NBA pregame ids could not be rechecked on the same date: the two events tried had no props posted, so the control tab returned nothing and the run gave no verdict.

Live double-double (19084) and triple-double (19083) resolve on both NBA games and carry the same Yes-only shape as WNBA, so they are captured and unwired for the reasons below. The NBA pregame equivalents of 13762 and 13759 are unconfirmed.

**WNBA double-double / triple-double: captured, deliberately not wired.** These four ids are confirmed against live payloads but are recorded here rather than in `dk_subcategories.py`, the same handling MLB's "X or Fewer" pitcher tabs get:

| Canonical market | subCategoryId (pregame) | subCategoryId (live) |
|------------------|-------------------------|----------------------|
| double-double | 13762 | 19084 |
| triple-double | 13759 | 19083 |

DraftKings quotes both as a single Yes selection per market, with `label` and `outcomeType` of `Yes` and no numeric `points` field. `_parse_milestone_threshold` reads an `N+` label or a numeric points value, so it returns `None` for every selection and `_milestone_selections_by_market_threshold` drops them all. The tab fetches cleanly and yields zero rows. Verified 2026-08-04 on event 34473297: id `13762` returns 11 double-double markets carrying real prices, every one discarded.

Wiring them needs two changes, not one. The parser needs an implicit threshold (a binary market is `1+`, giving line 0.5), and the pricing path needs a decision for single-rung ladders: `devig_milestone_fair_over` normalizes across a contiguous ladder segment of at least two rungs, and a binary market has exactly one, so it falls through to the assumed-hold shrink. Those markets also have no over/under rows to estimate a hold from, and they admit on the heavy no side, where an overstated fair probability produces the largest error.

**MLB** (pregame O/U — full slate) — `DK_MLB_PREGAME_STAT_CATEGORIES`; slate `DK_LEAGUE_SLATES["mlb"]` uses `league_id` 84240 and `slate_subcategory_id` 4519:

| Canonical market | subCategoryId (MLB) |
|------------------|---------------------|
| hits | 6719 |
| total_bases | 6607 |
| h+r+rbi | 17406 |
| runs | 17407 |
| singles | 17409 |
| doubles | 17410 |
| batting_walks | 17411 |
| earned_runs | 17412 |
| total_outs | 17413 |
| pitching_strikeouts | 15221 |
| pitching_walks | 15219 |
| hits_allowed | 9886 |
| rbi | 8025 |
| stolen_bases | 17408 |
| h+bb+er | 19459 |

`stolen_bases` and `h+bb+er` pregame O/U are DK-only (no Betr market in `MLB_ENABLED_MARKETS`).

**MLB pregame milestone** (verified 2026-07-27) — `DK_MLB_PREGAME_MILESTONE_STAT_CATEGORIES`:

| Canonical market | subCategoryId (MLB, pregame) |
|------------------|------------------------------|
| home_runs | 17319 |
| hits | 17320 |
| total_bases | 17321 |
| rbi | 17322 |
| stolen_bases | 18726 |
| xbh | 19451 |
| h+r+rbi | 17843 |
| h+r+sb | 19452 |
| h+sb | 19454 |
| h+bb+sb | 19455 |
| r+rbi | 19453 |
| runs | 17844 |
| singles | 17845 |
| doubles | 17846 |
| triples | 17847 |
| batting_walks | 17848 |
| batting_strikeouts | 17849 |
| pitching_strikeouts | 17323 |

**MLB live batter milestone** (verified 2026-07-23 on a KC@DET live game) — `DK_MLB_LIVE_MILESTONE_STAT_CATEGORIES`. Live pitcher milestone `pitching_strikeouts` verified 2026-07-27 (`17481`).

| Canonical market | subCategoryId (MLB, live) |
|------------------|---------------------------|
| batting_strikeouts | 17490 |
| home_runs | 17482 |
| total_bases | 17480 |
| rbi | 17479 |
| h+r+rbi | 18773 |
| stolen_bases | 18775 |
| batting_walks | 18774 |
| runs | 17488 |
| singles | 17485 |
| doubles | 17486 |
| triples | 17487 |
| hits | 17483 |
| pitching_strikeouts | 17481 |

**MLB live batter O/U** — additional live-only tab in `DK_MLB_LIVE_STAT_CATEGORIES`:

| Canonical market | subCategoryId (MLB, live) |
|------------------|---------------------------|
| stolen_bases | 17474 |

**MLB live pitcher O/U** (verified 2026-07-25) — `DK_MLB_LIVE_STAT_CATEGORIES`:

| Canonical market | subCategoryId (MLB, live) |
|------------------|---------------------------|
| pitching_strikeouts | 12960 |
| earned_runs | 19874 |
| hits_allowed | 12962 |
| pitching_walks | 12963 |
| total_outs | 17476 |
| h+bb+er | 19913 |

`h+bb+er` (hits + walks + earned runs) is DK-only — no matching Betr market, so it's captured but excluded from `MLB_ENABLED_MARKETS`. Live `stolen_bases` O/U (`17474`) is likewise DK-only.

Verify configured or pasted IDs: `python -m scripts.verify_dk_subcategories --event-id <event_id> --league mlb`. See [mlb.md](mlb.md).

Betr-only markets awaiting IDs are listed in `DK_NBA_PENDING_STAT_CATEGORIES` (skipped at scrape).

**Naming:** a stat that exists on both sides of the ball gets an explicit `batting_`/`pitching_` prefix on both canonical names (e.g. `batting_strikeouts` vs `pitching_strikeouts`, `batting_walks` vs `pitching_walks`) — see the convention note at the top of `config/market_maps.py`.

## O/U vs milestone tabs

- **O/U** (`line_kind: ou`): paired Over/Under with `points` — preferred for line matching.
- **Milestone** (`line_kind: milestone`): over-only `N+` labels; mapped to Betr half-point line `N - 0.5` (e.g. DK `2+` ↔ Betr `1.5`).

The scraper fetches O/U for every market in `DK_NBA_PREGAME_STAT_CATEGORIES` and milestone tabs when `DK_NBA_PREGAME_MILESTONE_STAT_CATEGORIES` has an ID. All tab calls run in parallel (capped by `DK_MARKETS_MAX_CONCURRENT`, default `6`); transient 403/429 responses are retried with backoff.

## League tab requests

Props come from the league endpoint, one request per prop tab. Pregame tabs go out together with the slate request; live tabs wait for the slate and go out only when it lists a live game: `league/leagueSubcategory/v1/markets?isBatchable=false&templateVars=<league_id>&eventsQuery=…&marketsQuery=…&include=Events&entity=events` (`build_league_events_url(league_id, <prop tab id>)`). The response holds that tab's `events`, `markets` and `selections` for every game DK lists; each market carries its game's `eventId`, so `split_markets_by_event` splits it and the per-tab flatten functions read each game as before. No cap or paging seen (13 NBA games, 15 NFL games, 2026-12).

The slate decides each game: `NOT_STARTED` takes pregame-tab rows, `STARTED`/`IN_PROGRESS` takes live-tab rows (`is_live`). A game that tips off between the slate and a tab call loses that run's rows only. Live league tabs hold the same odds as per-game calls sent in the same burst (2026-12-18, 12 live NBA games, two runs: 30 and 0 odds differed in ~5400 rows, against 0 and 9 for per-game vs per-game). An earlier probe that called them "stale" (2026-12-16) timed the two paths ~9 s apart; live odds move that fast.

`isBatchable=false` and the single-id `templateVars` copy DK's web client; `true` and the two-id form returned identical rows (2026-12-18).

## Scrape performance and rate limits

DraftKings serves markets through Akamai on `sportsbook-nash.draftkings.com`. Blocks show up as **403 Access Denied** (HTML), not JSON rate-limit bodies. The scraper treats 403/429 as **transient** and retries with backoff while a global semaphore limits in-flight market GETs.

A response hook (`BlockLedger`, shared in `block_ledger.py`) records each URL's final status, so a request still 403/429 after its retries counts as blocked. The `dk:<league>` entry in `scrape_coverage.json` carries `requests` and `blocked_requests`, and the coverage log line appends `blocked=N/M`. A scrape with no props and any block reports `failed` with `reason: "blocked"`, not `no_events`, so a blocked IP can't pass as a night with no games.

### HTTP budget (typical NBA slate, auto-discover)

| Step | Calls | Notes |
|------|------:|-------|
| League slate (event discovery) | 1 | Sent together with the pregame league tabs |
| Pregame league tabs | 22 | 11 O/U + 11 milestone, whatever the number of games |
| Live league tabs | 21 | Live O/U + milestone; sent only when the slate lists a live game |

An NBA run takes **23** requests pregame-only and **44** mid-slate, whatever the number of games (was 265 per pregame slate, then 21 more per live game). Mid-slate DK scrape: 11.5 s with live tabs per game, ~2 s with live league tabs (12 live games, 2026-12-18).

### Tuning `DK_MARKETS_MAX_CONCURRENT`

Set in `backend/config/.env` (see `backend/config/.env.example`).

| Value | Behavior |
|-------|----------|
| **4** | Safest if you still see 403 warnings; ~5–6 waves per event |
| **6** (default) | Balance from production debugging: ~4 waves per event |
| **8–10** | Faster when your IP is clean; watch logs for 403 retries |
| **12+** | Not recommended; reproduces the original burst that triggered Akamai |

Retries use delays **0.5s → 1s → 2s → 4s** (up to 5 attempts). A single subcategory that keeps failing adds up to ~7.5s of sleep before the scrape gives up on that tab.

### Wall-clock model (DK scrape only)

Assume ~100–200ms RTT per GET and no 403s:

```
market_time ≈ ceil(22 / DK_MARKETS_MAX_CONCURRENT) × RTT   # pregame league tabs
total ≈ RTT_league + market_time
```

Examples at **RTT = 150ms**:

| Phase | `MAX_CONCURRENT=2` | `=6` (default) | `=12` (old burst) |
|-------|-------------------:|---------------:|------------------:|
| Market waves | 11 | 4 | 2 |
| Market time | ~1.65s | ~0.6s | ~0.3s |
| + league | +0.15s | +0.15s | +0.15s |
| **Typical total** | **~1.8s** | **~0.75s** | **~0.45s** (often 403s) |

Real `./ev` runs **Betr, DK, and FanDuel scrapers in parallel**, so DK wall-clock overlaps with other books; only the DK column above is isolated time on the DK client.

### Implementation history (how we got here)

1. **Original** — `DraftKingsEngine` concurrency **12**; each market task fetched O/U **then** milestone **sequentially**, but up to 12 markets at once → bursts of ~11 simultaneous GETs to the same host. No retries, minimal browser headers. **Fast when it worked; intermittent 403 Access Denied** (Akamai).
2. **Post-403 hardening** — Global semaphore **2**, engine concurrency **2**, always-on league warm-up, browser-like headers, retries with long backoff (1s–6s). **Reliable but ~2–3× slower** on market fetches.
3. **Speed + safety** — One fan-out per event (`fetch_event_all_markets`, since removed): all 21 subcategory GETs share a pipeline limited by **`DK_MARKETS_MAX_CONCURRENT` (6)**. O/U and milestone for the same stat run in **parallel**. League called **once** on auto-discover (no duplicate warm-up). Keepalive pool on `httpx.AsyncClient`. Retries shortened for faster recovery.

4. **League tabs (current):** one request per prop tab for the whole league instead of per game × tab; pregame first (#51), then live, which deleted the per-game path.

**Compared to original:** similar theoretical parallelism but **controlled** (6 in flight, not 11), plus retries and headers so fewer hard failures.

**Compared to post-403 hardening:** **~2–4× faster** market phase at default 6, with similar reliability if 403s were environmental.

## Alternate lines

[`backend/scrapers/sportsbooks/dk_api.py`](../../backend/scrapers/sportsbooks/dk_api.py) ingests all Over/Under selections with a `points` value (main `MainPointLine` tag plus alternates). Each row includes `is_main_line`.

## Line alignment (Betr vs DK)

[`backend/core/line_adjustment.py`](../../backend/core/line_adjustment.py) resolves DK prices onto the Betr line.

**O/U (preferred):**

1. **exact** / **dk_alt** — DK has the same line (`corroborated: true`)
2. **dk_interpolated** — bracket between two DK O/U lines (logit interpolation)
3. **dk_extrapolated** — single O/U anchor (usually main); `corroborated: false`

**Milestone fallback** (when O/U is missing or only `dk_extrapolated`):

4. **dk_milestone_exact** / **dk_milestone_interpolated** / **dk_milestone_extrapolated** — over-only N+ ladder; always `corroborated: false`

Extrapolation shifts fair probabilities in logit space by `EXTRAPOLATION_LOGIT_SHIFT_PER_POINT[market]` per 1.0 point of gap (`anchor - target`). Lower target vs anchor raises over probability. Extrapolation is for diagnostics only until FanDuel (or other books) supply exact alts.

**+EV eligibility:** `find_ev_opportunities` ranks `exact`, `dk_alt`, `dk_interpolated`, `fd_exact`, `fd_alt`, and `multi_book_consensus` O/U quotes. Milestone and extrapolated paths remain diagnostics-only.

EV rows include `line_source`, `betr_line`, `dk_matched_line`, `dk_main_line`, `corroborated`, `dk_line_kind` (`ou` | `milestone`).

Milestone matches use over implied probability only; under fair prob is estimated as `1 - fair_over` (not a true DK under price). The pipeline logs `one-sided` on top rows when `plus_ev_milestone_caveat` is set.

## Flat Betr lines

Integer Betr lines (e.g. 4.0 rebounds) can push and void the DFS leg. Default pipeline **skips** them. Use `python -m core.pipeline_runner --include-flat-lines` to apply the v1 push-adjusted breakeven from [`backend/core/flat_line.py`](../../backend/core/flat_line.py).
