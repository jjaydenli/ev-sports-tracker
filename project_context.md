# Master Project Context: Multi-Platform EV Betting Engine

**Last verified:** 2026-12-28

## 1. Project Overview

+EV sports betting engine: compares fixed-payout player props on DFS apps (primarily **Betr**) against sharp sportsbook lines (**DraftKings**, **FanDuel**, **theScore Bet**). Standardizes naming, calculates no-vig fair value, outputs ranked JSON opportunities.

## 2. Tech Stack

- **Language:** Python async (`asyncio`, `httpx`)
- **DFS:** Betr GraphQL (`betr_api.py`, `betr_auth`)
- **Books:** DK REST (`dk_api.py`, `dk_engine.py`), FD REST (`fd_api.py`, `fd_engine.py`), theScore Bet GraphQL persisted-query (`tsb_api.py`, `tsb_auth.py`)
- **Headers:** `config/api_headers.py` (`BETR_*`, `DK_*`, `FD_*`, `TSB_*`; Betr JWT via `settings.py`/`betr_auth`)
- **Logging:** `loguru` · **Testing:** `pytest`, `pytest-asyncio` (offline fixtures only; `tests/conftest.py` fails a test that opens a connection)
- **Hosted board:** external cron → GitHub Actions `workflow_dispatch` (scrape; the only trigger, GitHub's scheduler fires hours late) → FastAPI on Render (`backend/web/`, `psycopg`) → Postgres on Neon → Next.js on Vercel (`frontend/`, ISR)

## 3. Platform-Specific Extraction Logic

Platform depth: [docs/betting_odds/](docs/betting_odds/). §3 is routing only — IDs, guards, and probes live in those docs.

### Betr (primary DFS)

- **Role:** Fixed-payout DFS props; primary DFS source.
- **Code:** `backend/scrapers/dfs/betr/` (`ensure_betr_token`: refresh grant, then password grant if refresh fails; GraphQL retry), `betr_parser.py`
- **Live:** `IN_PROGRESS` events + `isLive`/`marketStatus` gates; stamps `is_live`, `game`, `event_start`.
- **Probe:** `python -m scrapers.dfs.betr.betr_auth [--try-grant]` · `betr_api [LEAGUE]`
- **Detail:** [docs/betting_odds/betr.md](docs/betting_odds/betr.md)

### DraftKings (sharp sportsbook)

- **Role:** Primary sharp O/U + milestone (`N+`) ladders; main input to `core/ladder_index.py` and `core/line_adjustment.py`.
- **Code:** `dk_engine.py`, `dk_api.py`, `dk_parser.py`, `config/dk_subcategories.py`. One league request per prop tab, open markets split by `eventId` and partitioned by slate status; the slate goes first, then pregame tabs only when it lists a pregame game and live tabs only when it lists a live one.
- **Live (MLB, WNBA, NBA):** Pregame + in-play O/U and N+ milestone tabs via the pregame/live × ou/milestone grid (`subcategories_for_league`, `config/dk_subcategories.py`); DK reissues subCategoryIds per game state. MLB: new combo keys (`xbh`, `h+r+sb`, `h+sb`, `h+bb+sb`, `r+rbi`) are DK-captured; under-side "X or Fewer" pitcher tabs stay docs-only. WNBA: O/U ids match NBA's exactly; pregame milestone ids shared again (2026-12-07), NBA keeps its own dict for `blocks`/`steals`/`stl+blk`; live `reb+ast` O/U still pending. NBA: live O/U and milestone ids wired 2026-11-01 for all 11 pregame markets (`stl+blk` O/U only).
- **Detail:** [docs/betting_odds/draftkings.md](docs/betting_odds/draftkings.md)

### FanDuel (sharp sportsbook)

- **Role:** Second sharp book. NBA pregame and live O/U + milestones (live rows tagged `is_live`), MLB pregame O/U + milestones; one page per market in each state (`config/fd_markets.py`). **No live FD MLB.**
- **Code:** `fd_api.py`, `fd_engine.py`, `fd_parser.py`, `config/fd_markets.py`, `config/fd_competitions.py`
- **Detail:** [docs/betting_odds/fanduel.md](docs/betting_odds/fanduel.md)

### theScore Bet (sharp sportsbook)

- **Role:** Third sharp book (`tsb`). GraphQL persisted queries + anonymous JWE auth; the app version is discovered from the live web bundle once per run, pinned `TSB_APP_VERSION` as backup.
- **Code:** `tsb_api.py`, `tsb_auth.py`, `tsb_engine.py`, `tsb_parser.py`, `config/tsb_*.py`
- **MLB, NBA:** Pregame + live O/U + milestones (NBA: one request per market for the whole league; MLB: per game); OPEN-only guard; `_parse_odds` maps `"Even"` → `+100`.
- **Detail:** [docs/betting_odds/thescore-bet.md](docs/betting_odds/thescore-bet.md)

### League CLI shortcuts

Default: all leagues (NBA, MLB, WNBA). Filter with `--mlb` / `--nba` / `--wnba` and/or `--leagues mlb,wnba` (shorthand unions with `--leagues`; same on `./loop`).

| League | Books | Filter |
|--------|-------|--------|
| MLB | Betr + DK/FD/theScore Bet (FD pregame only) | `./ev --mlb` |
| WNBA | Betr + DK (FD skipped) | `./ev --wnba` |
| NBA | Betr + DK/FD/theScore Bet | `./ev --nba` |

`--live-only` scrapes in-progress games only: DK and theScore Bet skip pregame events, Betr keeps live rows, FD scrapes NBA live games and skips leagues with no live tabs (`no_live_support`). It cannot combine with `--skip-scrape`.

## 4. Quantitative Modeling & Math

- **Display vs matching:** the match key never reads `game` (AWAY@HOME), but `engine._may_be_in_game` drops a book row whose game lacks the Betr player's team; an unknown team code keeps the row and warns once. `config/team_abbrev.py` maps FD full names to Betr codes and holds each league's other spellings; Betr, DK and theScore Bet strings pass through as emitted. EV rows take `game` from the Betr prop.
- **Match keys:** `core/ladder_index.py` — `build_match_context_key` → `player|market|league|[event_hour]|[live]`; `build_player_market_key` → `player|market|[event_hour]|[live]`. `player` ignores case, accents, dots, apostrophes, hyphens and a trailing Jr/Sr/II/III/IV (`engine.normalize_player_name`); rows keep Betr's spelling. On load, `engine.use_betr_names` gives a book's player Betr's spelling when one first name shortens the other (Cam, Cameron) and exactly one Betr player missing from that book fits. Pregame: `event_hour` = UTC hour-floor when `event_start` present. Live: omit `event_hour` (`|live` suffix only). Pregame without `event_start` fails closed. Two same-named players under one key are told apart by team; when that cannot (rows still from two of a book's events, or one line at two prices), the `pm_key` drops for that book. `engine.index_by_match_context` indexes each book's rows by match-context key once per scan; each Betr prop looks up its bucket, for the board and match stats alike.
- **Market mapping:** `PLATFORM_MARKET_MAPPINGS` → `MARKETS` in `config/market_maps.py`; a stat on both sides of the ball gets explicit `batting_`/`pitching_` prefixes on both names, never one bare shared name.
- **De-vig (O/U):** American odds → implied probs; multiplicative removal in `utils/math_utils.py`.
- **De-vig (milestone):** affine logit cut per book and game state (`measure_milestone_cut` / `apply_milestone_cut`, `core/resolution_math.py`); `engine._index_books` re-measures the offset each run from rungs at the same book's O/U lines (config default below `MILESTONE_CUT_MIN_SHARED_LINES`), logs it (DEBUG; WARNING on the default), and writes `fair_over` on every rung. Every exact rung is admitted, both sides.
- **o0.5 equivalence:** `_filter_sharp_props_by_match_context` may borrow `hits`↔`total_bases` at line 0.5 per book (`O05_EQUIVALENT_MARKETS`) by looking up the other market's bucket, including one-sided milestone props.
- **Real prices vs estimates:** a book's odds fields hold only prices it posts; a price estimated between two lines leaves them empty, and the row's `sharp_by_book` names it `*_interpolated`. `hit_pct_by_book` holds each averaged book's fair chance of the row's side at the Betr line. `ladder_rungs` (keyed by book) carries each book's real prices just below and above the Betr line, O/U and milestone merged per line (`nearest_ladder_rungs`, `core/ladder_index.py`) and marks the `nearest` one, which the terminal and web show when the book has no price at the Betr line (the web's opened row shows both); it never feeds EV.
- **Line gaps:** a Betr line between two of a book's own lines is priced by `interpolate_fair_over` (`core/resolution_math.py`): a capped quadratic in probit on `line ** a`, `a` from `LINE_AXIS_EXPONENT` / `LINE_AXIS_EXPONENT_BY_MARKET`. Per book, in order: exact O/U, between two O/U lines, exact rung, between two rungs (rungs only, never the O/U). A line past a book's last one is refused, never extrapolated, and counted in `unmatched_betr_no_dk_bracket`.
- **EV resolution:** `config/sharp_books.py` registry drives `resolve_book_sharp_quote` in `core/line_adjustment.py`; multi-book assembly in `core/multi_book_resolver.py`. Ladder indexing in `core/ladder_index.py`. `ResolvedSharpQuote` stores `ev_line_kind` + `per_book` (`BookQuote` per book); output JSON flat keys derived via `book_quote()`. Every book with a fair price at the Betr line, quoted or estimated, enters one weighted average (`SHARP_BOOK_WEIGHTS_*`, `multi_book_consensus`), carried as one unrounded `fair_over`; a book that cannot price the line is left out of `sharp_books`. An average with any milestone member keeps the milestone caveat fields. `DFSSide` / `BETR` in `engine.py` for DFS-side config. One EV row per Betr prop: `_pick_side` keeps the higher-EV allowed side (both share one breakeven), or a single `O/U` row when the de-vig is an exact 50/50. `plus_ev` when `ev > 0`; optional `--min-ev` filters output (`ev >=` threshold, default none).

## 5. Architecture & File Structure

```text
ev-sports-tracker/
├── scripts/                            # check_arch_sync.sh; local-board.sh (root package.json `npm run dev`: uvicorn web.local_board + next dev, BOARD_LOCAL=1)
├── docs/design/                        # architecture decision records
├── .github/workflows/                  # ci.yml; page-tests.yml (frontend changes only); live-board.yml (4x/day scrape → web.publish)
├── frontend/                           # Next.js hosted board (app/, components/, fonts/ (OFL caps subset), lib/{board-fields,books,market-words}.json, lib/{filters,search,keys}.ts, lib/*.test.ts via Vitest, page-tests/ via Playwright on the built page, public/books/)
├── ev                                    # → backend pipeline_runner
├── loop                                  # ./ev loop; all leagues, no default --min-ev; colored table + toast
└── backend/
    ├── pyproject.toml                  # deps, pytest, ruff, mypy config; lint/type CI gate
    ├── uv.lock, .python-version        # exact dep pins; Python 3.13 for uv
    ├── config/                         # headers, market_maps, sharp_books, team_abbrev, settings, *_{subcategories,markets,competitions,queries}, pipeline_sources
    ├── scripts/                        # probe_fd_*, probe_tsb_*, verify_dk_*, discover_prop_tabs
    ├── utils/                          # math_utils, formatting
    ├── scrapers/
    │   ├── dfs/betr/                   # betr_api, betr_auth, betr_engine
    │   └── sportsbooks/                # dk/, fd/, tsb/ (each: api + engine; tsb/ adds auth), block_ledger
    ├── parsers/                        # betr, dk, fd, tsb parsers + normalize.py
    ├── core/
    │   ├── engine.py, line_adjustment.py, ladder_index.py, resolution_math.py, multi_book_resolver.py, flat_line.py
    │   ├── ev_pipeline.py, ev_display.py  # ranked JSON + console table (column registry, EV% tiers, Stack/dim/ms-grey), ev_run_diff.py
    │   ├── pipeline_scrape.py, pipeline_artifacts.py, scrape_result.py
    │   ├── pipeline_timing.py, pipeline_runner.py  # exclusive processed-dir lock
    ├── web/                            # app (board API), models, store (board_runs; FileBoardStore + last-board snapshot), publish (scrape-job poster), local_board (local-only app: disk board, page-started ./ev or ./loop, stop, shutdown)
    ├── data/raw|processed/             # gitignored; .pipeline_run.lock for single-writer ./ev; processed/last_good_board/ (local board, run diff)
    └── tests/                          # fixtures, integration, unit
```

**EV data flow:** `./ev` (exclusive lock on `data/processed`) → per-league scrape (betr; dk, fd, tsb; a book with no props and any failed request reads `failed`, not `no_events`) → `normalize.py` (`*_normalized.json`) → `ev_pipeline.py` (`priced_board.json`, diffs, coverage) → match-context filter → sharp resolve → consensus → ranked JSON + colored console table (`ev_display.py`); INFO shows numbered step lines, the table and one `refresh summary` block, `LOGURU_LEVEL=DEBUG` adds per-source lines. `./loop` re-runs `./ev` (no default `--min-ev`), reprints the table with new-row highlight; toasts only for new `plus_ev` rows (and `ev >=` threshold when `--min-ev` is set). Ctrl-C, Stop or a cancel ends `./ev` with `run stopped by interrupt` and exit 130 (`./loop`: `stopped on run #N`, exit 130). Hosted board: scheduled `./ev --top-n all --books dk,fd,tsb` → `web.publish` (exit 0 + same `run_id`: `ok` with rows, `empty` without, both replace the board; anything else `failed` keeps the previous one; a failed DFS source, or a book that failed where a DFS source has props, turns the run red after posting, so GitHub emails the owner; the step summary gives the verdict and a failed-sources table; `./ev` exits 1 only with zero rows and an unscraped league) → `POST /api/runs` (a failed publish names who refused it, the API or Render before the API ran, with per-attempt seconds) → `board_runs` → `GET /api/board` → page. Local board: same page over `data/processed` via `web.local_board` (never mounted by `create_app`); Refresh/Auto-refresh spawn `./ev`/`./loop --top-n all`, each its own Stop; `./ev` copies every completed run's board, empty ones too, to `last_good_board/` before it unlocks, which the local API reads mid-run, so every Auto-refresh run reaches the page and the board survives a wipe or a failed run.

**Console table vocabulary** (`ev_display.py`): raw `adjustment_method` never renders. `Src` collapses to a real quote (`exact`, `exact·N` = N books corroborating) or an inferred one (`ms◆` one-sided milestone, `adj` line adjusted off the ladder), unknown → `?`; an averaged row takes its weakest member's label (`adj`, then `ms◆`, then `exact·N`). `Stat` renders `MARKET_ABBREV` (betting notation, keyed on canonical markets); `O/U` renders `▲`/`▼` (`O/U` for an exact coin flip). A book cell with a grey line before its odds is that book's nearest real line, not a price at the Betr line. A column registry owns order, headers, widths and per-column style roles. `Stack` marks every row of a same-team cluster with ≥2 distinct players; a per-player dim marks non-best rows, with only the player's best EV bright, and a dimmed row drops its EV% colour. A new row is yellow, bold when it is the player's best and dim when not. Src is grey unless it reads exact; Hit% and EV% never go grey. Book identity and main-vs-alt stay in `board.json`'s `sharp_by_book`, not the terminal.
