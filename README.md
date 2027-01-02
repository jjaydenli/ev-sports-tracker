# AlphaOdds

[![CI](https://github.com/jjaydenli/ev-sports-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/jjaydenli/ev-sports-tracker/actions/workflows/ci.yml)

**Hosted board: https://alphaodds.vercel.app** (the latest scheduled scrape, refreshed four times a day)

![The AlphaOdds board ranking NBA player props by fair hit chance](docs/images/board.png)

*Ranked plays from an NBA slate, best fair hit chance first; green rows clear Betr's breakeven. The status pill shows when the scrape ran and whether every source succeeded.*

Finds +EV (positive expected value) player prop bets by comparing fixed-payout DFS lines (Betr) against sharp sportsbook prices. A Python pipeline scrapes, normalizes, and de-vigs three sportsbooks with undocumented APIs (DraftKings, FanDuel, and theScore Bet, formerly ESPN BET) and ranks opportunities by edge; a FastAPI and Next.js board publishes the results.

## Technical highlights

- **API reverse engineering**: all three sportsbooks have unpublished APIs. theScore Bet uses GET-based GraphQL persisted queries with an encrypted JWE bearer token (minted anonymously via a `Startup` op; cached and reactively re-minted on 401). DraftKings and FanDuel use undocumented REST endpoints discovered through DevTools captures.

- **De-vig algorithm for one-sided markets**: sportsbooks offer milestone props (`N+` over-only) with no paired under, making standard two-sided de-vigging impossible. Where a book posts an `N+` rung at the same line as its own two-sided O/U, the O/U's no-vig price shows how much margin the rung carries. Each run fits that margin per book and game state as a log-odds offset (the slope is fixed in config) and removes it from every rung.

- **Match-context resolution**: props across books are matched on a canonical key `player|market|league|event_hour|live` where `event_hour` is the UTC hour-floor of game start. This eliminates cross-day ladder drift (e.g. a player listed for tomorrow's game being priced against today's Betr prop) and disambiguates MLB doubleheaders without special-case logic.

- **Data-driven book registry**: a `SharpBookConfig` dataclass lists the sharp books, and every book resolves through the same code: its own line, then a price between two of its lines, then its milestone ladder.

## How it works

```
Betr (DFS)    ──┐
DraftKings    ──┤──▶  normalize  ──▶  match-context filter  ──▶  per-book resolve  ──▶  ranked +EV output
FanDuel       ──┤                         (canonical key)          (de-vig + ladder)
theScore Bet  ──┘
```

Each run scrapes all configured sources in parallel, normalizes to a shared `NormalizedProp` schema, then for each Betr prop filters the sharp pool to the same game snapshot before building O/U or milestone ladders. Every book that can price the line, from a posted price or from the two lines around it, enters one weighted average.

![Ranked output from ./ev](docs/images/cli-ranked.png)

*Ranked output from `./ev` on the same slate. `[TEAM]` is the player's team, a shared color bar marks teammates (a correlated stack), a dimmed row is a player's weaker duplicate, and `exact·2` means two books quoted the exact line. ESPN is empty because this capture predates theScore Bet's NBA scrape.*

Architecture decisions: [`docs/design/`](docs/design/)

## How the hosted board works

```
External cron (4x/day)
  │ workflow_dispatch
  ▼
GitHub Actions                 ──▶  FastAPI (Render)  ──▶  Postgres (Neon)  ◀──  Next.js page (Vercel, ISR)
  ./ev --top-n all --books dk,fd,tsb  POST /api/runs        board_runs table        GET /api/board
  python -m web.publish
```

A workflow (`.github/workflows/live-board.yml`) runs the pipeline four times a day and posts the run with `web.publish`. An external cron triggers it on time; GitHub's own scheduler is not used, since it can fire hours late, after games start. Each run's page opens with a summary: whether the board updated, and which sources failed. A run that completes replaces the board, even with zero rows, so a prop a later run found gone never stays up; a failed run keeps the previous board and marks it stale. The page is statically generated and revalidated every five minutes, so visitors never wait on the API waking up.

## Setup

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/), which fetches Python 3.13 if it is missing. `./ev` needs Betr credentials (below); the sportsbooks need none.

```bash
cd backend
uv sync && source .venv/bin/activate   # rerun uv sync after pulling a dependency change
cp config/.env.example config/.env   # fill in credentials; never commit this file
```

**Betr auth:** set `BETR_REFRESH_TOKEN` + `BETR_KEYCLOAK_TOKEN_URL` (from DevTools on login). Probe: `python -m scrapers.dfs.betr.betr_auth --try-grant`. See [`docs/betting_odds/betr.md`](docs/betting_odds/betr.md).

```bash
pytest -q   # 800+ tests, offline fixtures only
```

Frontend checks, once `npm --prefix frontend ci` has run ([Run the board locally](#run-the-board-locally)):

```bash
cd frontend && npm test && npx tsc --noEmit && npm run lint
npx playwright install chromium webkit   # once
npm run test:page                        # taps through the built page in Chrome and Safari's engine
```

## Usage

From the repo root (activates `backend/.venv` automatically):

```bash
./ev
```

Runs all configured leagues (NBA, MLB, WNBA): parallel scrape → normalize → EV scan. Output written to `backend/data/processed/`:

| File | Contents |
|------|----------|
| `priced_board.json` | Priced props, best EV first (default top 15) |
| `ev_run_diff.json` | New / removed / improved vs previous run |
| `match_report.json` | Match rates by league and source |
| `scrape_coverage.json` | Per-source scrape status |
| `unmatched_betr.json` | Betr lines with no sharp match |

**Useful flags:**

```bash
./ev --mlb                      # MLB only
./ev --books dk,tsb             # subset of sharp books
./ev --top-n 25 --min-ev 0.02   # top 25 with EV >= 2%
./ev --top-n all                # every ranked row (the hosted board adds --books dk,fd,tsb)
./ev --scrape-only              # scrape + normalize, skip EV
./ev --live-only --nba          # in-progress games only (skips pregame)
./ev --timing                   # wall-clock time per league scrape
LOGURU_LEVEL=DEBUG ./ev         # per-source detail (default: steps, table, summary)
```

Platform-specific API notes: [`docs/betting_odds/`](docs/betting_odds/)

## Run the board locally

```bash
npm --prefix frontend ci   # once
npm run dev                # from the repo root
```

Beyond [Setup](#setup), it needs no other configuration: it starts its own board API over this checkout's runs, so no URL or hosted service is involved. Refresh and Auto-refresh run a real scrape, so they need the Betr credentials from Setup.

Serves the same board page at `http://localhost:3000` over this checkout's runs, with run controls in the status pill:

- **Refresh** runs `./ev --top-n all` once. Terminal runs need `--top-n all` too for the full board.
- **Auto-refresh** runs `./loop --top-n all` for about five minutes (the pill shows the stop time), and the page reloads after each run.
- **Stop** (the button that started the run) ends a run the page started. A run stopped mid-scrape writes nothing, and the previous board stays up.
- **Shut down** stops both servers and any page-started run, as Ctrl-C does in the terminal.

To work on the page against another board API instead, run `npm run dev` inside `frontend/` with `BOARD_API_URL` set to that API: `cp frontend/.env.example frontend/.env.local` and fill it in. That page has no run controls, as on the hosted board.

## Repository layout

```
ev-sports-tracker/
├── ev                    # entry point → backend/core/pipeline_runner.py
├── .github/workflows/    # ci.yml (tests, lint, types), page-tests.yml (browser tests), live-board.yml (scheduled scrape)
├── frontend/             # Next.js hosted board page
│   ├── app/              # page (revalidates every 5 min), layout, error page
│   ├── components/       # board table, status pill, tooltips
│   └── lib/              # board API client, field and book metadata
└── backend/
    ├── config/           # SharpBookConfig registry, market maps, headers, league/source registry
    ├── scrapers/         # Betr (DFS) and DraftKings / FanDuel / theScore Bet engines
    ├── parsers/          # per-book parsers → shared NormalizedProp schema
    ├── core/             # ladders, de-vig math, resolution, EV engine, CLI orchestrator
    ├── web/              # board API (FastAPI), run store, publisher
    └── tests/            # unit tests on captured API payloads (no live network)
```

## Security

Credentials load from `config/.env` via `os.getenv()`; nothing is hardcoded, and `.env` files are gitignored.
