# One row per prop, and runs that say why they failed

## Context

The board is about to be read by people who did not run it: a scheduled job pushes each run to a
hosted page. Four behaviours that were tolerable at a terminal would mislead there. A plain `./ev`
(no `--min-ev`) printed both legs of every two-way market. A dead Betr token deleted the previous
board before the run stopped. A DraftKings scrape blocked by Akamai reported `no_events`, which is
what a night with no games looks like. An empty board logged a green success line.

## Design decisions

- **One EV row per DFS prop, chosen inside the engine loop.** `_pick_side` in `core/engine.py`
  keeps the higher-EV side the DFS book allows. Both sides of a Betr prop share one breakeven, so
  that is the side with the higher fair probability, and no cross-row dedup key is needed. Choosing
  before the `--min-ev` filter gives the same output as dedup after it, since the kept side passes
  whenever the dropped one would.
- **An exact 50/50 de-vig becomes one `O/U` row.** Picking a side there would be arbitrary.
  Tolerance is `1e-9` on the unrounded fair probabilities, so only a truly symmetric sharp line
  collapses.
- **Betr auth fails fast, before anything is wiped.** Without Betr there is no EV, so scraping the
  books anyway buys nothing. The check moves ahead of `wipe_files`, so the last good board stays
  on disk. Both auth failure paths (refresh rejected, token rejected by validation) are caught, and
  the run prints a re-capture hint.
- **Coverage records why a run stopped.** An auth failure writes `scrape_coverage.json` with each
  `betr:<league>` entry `failed`, `reason: "auth"`. A scheduled run can read the reason instead of
  parsing logs.
- **Failures are counted from final answers, not attempts, for every book.** Request and response
  hooks on each scrape client (`BlockLedger`) keep the last answer per URL. A request that 403s and
  then succeeds on retry is served; one with no reply, still 400 or up, or a page that could not be
  read, failed. One counter covers all three books, where raising in each engine would need the rule
  three times.
- **No props plus any failed request is `failed`, never `no_events`.** `error` gives the counts by
  status, and `reason` is `"blocked"` when any was 403/429. The accepted cost: a quiet night with
  one failed page also reads `failed`. theScore Bet can answer 200 without the game list, which no
  status shows, so that raises. A partial block stays `ok`, with
  `requests` and `blocked_requests` in coverage and `blocked=N/M` on the summary line, so a drop in
  DraftKings props can be told apart from games ending.
- **An empty board is a warning with a reason.** Either nothing reached `--min-ev`, or no Betr prop
  resolved to an EV-eligible sharp line.
- **`./ev` exits 1 only when a league went unscraped and the run has no rows.** A league is
  unscraped when a DFS source failed in it, or a DFS source has props there and every book that
  ran there failed (`unscraped_leagues`). Judged per league, so one league's empty answer never hides
  another's failure. Any other run with nothing to price writes an empty, same-run
  `ev_opportunities.json` and exits 0 (`empty`), so `./loop` keeps going on an empty slate. A run
  with rows exits 0 whatever failed; `web.publish` turns it red when a DFS source
  failed, or a book failed in a league where a DFS source has props, so a failure that costs prices
  emails the owner. The site's failed-sources line uses the same rule. Any other failed book, such as
  one in an off-season league, is listed in the step summary only.

## Non-goals

- Canonicalizing DraftKings team codes. EV rows take `game` from the Betr prop, so a sharp book's
  `game` string only reaches its normalized board JSON.

## Files / modules

| Path | Change |
|------|--------|
| `backend/core/engine.py` | `_pick_side`, one append per prop |
| `backend/core/pipeline_runner.py` | auth before wipe, auth-failure coverage, `blocked=N/M` in the summary, the per-league exit rule |
| `backend/core/pipeline_artifacts.py` | `unscraped_leagues`, `failures_missing_from_board` |
| `backend/core/ev_pipeline.py` | `_empty_board_reason` |
| `backend/core/pipeline_scrape.py`, `core/scrape_result.py` | one result builder for all books, `requests` / `blocked_requests` |
| `backend/scrapers/sportsbooks/block_ledger.py`, the three book engines | `BlockLedger` and its hooks |
| `backend/web/publish.py` | which failures turn the run red |
| `backend/config/team_abbrev.py` | NBA full names in Betr's NBA codes |

## Test plan

- Side pick: hand-computed EV for -140/+120 (+0.0166, both orientations) and -115/-105 (-0.0346);
  -115/-115 gives one `O/U` row at 50.0%. Golden snapshots lose five losing-leg rows and nothing
  else.
- Auth: both failure paths leave the prior `ev_opportunities.json` and normalized boards in place
  and write `reason: "auth"` coverage.
- Each book: a 403, a 500 and no reply on the game list, or on every prop page, report `failed`
  with the served status in `error`; an empty game list reports `no_events` after one request.
- DraftKings: a slate block and a markets-only block both report `blocked`; a partial block stays
  `ok` with counts matching the transport's own tally. Counting any URL that ever saw a 403 fails
  the retry test.
