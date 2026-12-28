import { describe, expect, it } from "vitest";

import { pillState } from "@/components/StatusPill";
import type { Board, LatestRun } from "@/lib/board";

const BOARD: Board = { run_id: "old", generated_at: "2026-11-19T23:04:05Z", props: [] };
const SCRAPED = "2026-11-20T01:00:00Z";
const FIVE_MIN_LATER = Date.parse("2026-11-20T01:05:00Z");
const NINETEEN_H_LATER = Date.parse("2026-11-20T20:00:00Z");

function run(outcome: LatestRun["outcome"]): LatestRun {
  if (outcome !== "failed") {
    return { run_id: "new", generated_at: SCRAPED, outcome, exit_code: 0, sources: {} };
  }
  return {
    run_id: "new",
    generated_at: SCRAPED,
    outcome,
    exit_code: 1,
    sources: {
      "dk:NBA": {
        status: "failed",
        reason: "blocked",
        prop_count: 0,
        requests: 10,
        blocked_requests: 10,
      },
    },
  };
}

describe("pillState", () => {
  it.each([
    ["no run yet", null, BOARD, FIVE_MIN_LATER, false, "warn", "No scrape runs yet"],
    [
      "failed, hosted board",
      run("failed"),
      BOARD,
      FIVE_MIN_LATER,
      false,
      "danger",
      "Couldn't refresh · showing board from Nov 19, 3:04 PM PT",
    ],
    ["failed, hosted board, no board", run("failed"), null, null, false, "danger", "Couldn't refresh"],
    [
      "failed, local board",
      run("failed"),
      BOARD,
      FIVE_MIN_LATER,
      true,
      "danger",
      "Last scrape failed: DraftKings blocked · showing board from Nov 19, 3:04:05 PM PT",
    ],
    ["ok", run("ok"), BOARD, FIVE_MIN_LATER, false, "ok", "Scraped 5m ago · Nov 19, 5:00 PM PT"],
    ["empty", run("empty"), null, FIVE_MIN_LATER, false, "warn", "Scraped 5m ago · Nov 19, 5:00 PM PT"],
    ["ok, stale", run("ok"), BOARD, NINETEEN_H_LATER, false, "warn", "Board is 19h old · Nov 19, 5:00 PM PT"],
    ["ok, server render", run("ok"), BOARD, null, false, "ok", "Scraped Nov 19, 5:00 PM PT"],
  ] as const)("%s", (_, latest, board, nowMs, local, tone, text) => {
    const state = pillState(latest, board, nowMs, local);
    expect({ ...state, text: state.text.replace(/\s/g, " ") }).toEqual({ tone, text });
  });
});
