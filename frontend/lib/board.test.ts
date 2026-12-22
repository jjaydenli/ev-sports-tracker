import { afterEach, describe, expect, it, vi } from "vitest";

import {
  BETR,
  F,
  type LatestRun,
  REVALIDATE_SECONDS,
  type RunOutcome,
  emptyCause,
  failedSources,
  fetchBoard,
  formatList,
  formatPacificTime,
  hitHeaderTip,
  lineSourceWords,
  pickLine,
  refreshGaps,
} from "@/lib/board";

// 23:04:05 UTC on Nov 19 is 3:04:05 PM in Los Angeles (PST, UTC-8).
const ISO = "2026-11-19T23:04:05Z";

/** ICU puts a narrow no-break space before AM/PM; compare words, not space characters. */
function spaced(text: string): string {
  return text.replace(/\s/g, " ");
}

describe("formatPacificTime", () => {
  it("leaves seconds off by default, as the live board shows it", () => {
    expect(spaced(formatPacificTime(ISO))).toBe("Nov 19, 3:04 PM PT");
  });

  it("adds seconds only when asked", () => {
    expect(spaced(formatPacificTime(ISO, { seconds: true }))).toBe("Nov 19, 3:04:05 PM PT");
    expect(spaced(formatPacificTime(ISO, { seconds: false }))).toBe("Nov 19, 3:04 PM PT");
  });

  it("drops the day only when asked", () => {
    expect(spaced(formatPacificTime(ISO, { seconds: true, date: false }))).toBe("3:04:05 PM PT");
  });
});

describe("fetchBoard cache window", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  /** The `revalidate` fetchBoard hands to fetch, the process boundary. */
  async function revalidateFor(local: string | undefined): Promise<unknown> {
    vi.stubEnv("BOARD_API_URL", "http://api.test");
    vi.stubEnv("BOARD_LOCAL", local);
    const fetchStub = vi.fn(async (_url: string, _init?: { next?: { revalidate?: unknown } }) =>
      Response.json({ board: null, latest_run: null }),
    );
    vi.stubGlobal("fetch", fetchStub);
    await fetchBoard();
    return fetchStub.mock.calls[0]?.[1]?.next?.revalidate;
  }

  it("never caches on the local board", async () => {
    expect(await revalidateFor("1")).toBe(0);
  });

  it.each([undefined, "", "0"])("keeps the live window when BOARD_LOCAL is %j", async (value) => {
    expect(await revalidateFor(value)).toBe(REVALIDATE_SECONDS);
  });
});

describe("pickLine", () => {
  it("spells the side out before Betr's line", () => {
    expect(pickLine({ [F.side]: "under", [F.line]: 6.5 })).toBe("Under 6.5");
    expect(pickLine({ [F.side]: "over", [F.line]: 24.5 })).toBe("Over 24.5");
  });

  it("shows only the line when the side is missing", () => {
    expect(pickLine({ [F.line]: 6.5 })).toBe("6.5");
  });
});

describe("hitHeaderTip", () => {
  // -120 implies 120 / 220 = 54.5454...%, shown to two places.
  it("states Betr's payout and breakeven from the lowest breakeven on the board", () => {
    const rows = [{ [F.betrBreakevenPct]: 57.1 }, { [F.betrBreakevenPct]: 54.5455 }];
    expect(hitHeaderTip(rows)).toBe("Betr pays -120 on every pick. Breakeven 54.55%.");
  });

  it("has no tip when no row carries a breakeven", () => {
    expect(hitHeaderTip([{}])).toBeUndefined();
  });
});

function runWith(outcome: RunOutcome, statuses: Record<string, string>): LatestRun {
  const sources = Object.fromEntries(
    Object.entries(statuses).map(([key, status]) => [
      key,
      { status, reason: null, prop_count: 0, requests: null, blocked_requests: null },
    ]),
  );
  return { run_id: "r", generated_at: ISO, outcome, exit_code: 0, sources };
}

describe("formatList", () => {
  it.each([
    [[], ""],
    [["NBA"], "NBA"],
    [["NBA", "WNBA"], "NBA and WNBA"],
    [["NBA", "WNBA", "MLB"], "NBA, WNBA, and MLB"],
  ])("%j reads %j", (items, expected) => {
    expect(formatList(items)).toBe(expected);
  });

  it("puts the comma before the last of three consensus books", () => {
    const row = {
      [F.lineSource]: "multi_book_consensus",
      [F.sharpBooks]: ["DraftKings", "FanDuel", "ESPN"],
    };
    expect(lineSourceWords(row)).toBe(
      "Fair price at Betr's number, averaged across DraftKings, FanDuel, and theScore Bet",
    );
  });
});

describe("emptyCause", () => {
  it.each([
    ["no Betr league ok", { "betr:NBA": "no_events", "betr:WNBA": "skipped", "dk:NBA": "ok" }, "No Betr props right now"],
    ["Betr ok, no book ok", { "betr:NBA": "ok", "dk:NBA": "no_events", "espn:NBA": "skipped" }, "No book lines posted"],
    ["both ok, nothing matched", { "betr:NBA": "ok", "dk:NBA": "failed", "fd:NBA": "ok" }, "No book lines match Betr's props"],
  ])("%s", (_case, statuses, expected) => {
    expect(emptyCause(runWith("empty", statuses), BETR)).toBe(expected);
  });

  it("names no cause under a failed run, whose sources are not the board's", () => {
    expect(emptyCause(runWith("failed", { "betr:NBA": "failed", "dk:NBA": "ok" }), BETR)).toBeNull();
  });

  it("names no cause with no run", () => {
    expect(emptyCause(null, BETR)).toBeNull();
  });
});

describe("failedSources", () => {
  const BETR_OK = { "betr:NBA": "ok", "betr:MLB": "ok", "betr:WNBA": "ok", "betr:NHL": "ok" };

  it.each([
    ["one league", { ...BETR_OK, "dk:NBA": "failed", "dk:MLB": "ok" }, [["DraftKings", "NBA"]]],
    ["two leagues", { ...BETR_OK, "dk:NBA": "failed", "dk:WNBA": "failed", "dk:MLB": "ok" }, [["DraftKings", "NBA and WNBA"]]],
    [
      "three leagues, in league order",
      { ...BETR_OK, "dk:WNBA": "failed", "dk:NBA": "failed", "dk:MLB": "failed", "dk:NHL": "skipped" },
      [["DraftKings", "NBA, MLB, and WNBA"]],
    ],
    ["two sources, in column order", { "betr:NBA": "ok", "betr:WNBA": "failed", "fd:NBA": "failed" }, [["FanDuel", "NBA"], ["Betr", "WNBA"]]],
    ["nothing failed", { "dk:NBA": "ok", "fd:NBA": "skipped" }, []],
    ["a book failing where Betr has no props", { "betr:NBA": "ok", "betr:MLB": "no_events", "dk:NBA": "ok", "dk:MLB": "failed" }, []],
    ["Betr failing counts whatever else ran", { "betr:WNBA": "failed", "dk:WNBA": "no_events" }, [["Betr", "WNBA"]]],
    [
      "another app's props and failures stay off Betr's page",
      { "betr:NBA": "ok", "dabble:MLB": "ok", "dabble:NBA": "failed", "dk:MLB": "failed" },
      [],
    ],
  ])("%s", (_case, statuses, expected) => {
    const found = failedSources(runWith("ok", statuses), BETR).map(({ name, leagues }) => [name, leagues]);
    expect(found).toEqual(expected);
  });

  it.each(["empty", "failed"] as const)("lists nothing under an %s run", (outcome) => {
    expect(failedSources(runWith(outcome, { "betr:NBA": "ok", "dk:NBA": "failed" }), BETR)).toEqual([]);
  });
});

describe("refreshGaps", () => {
  const DK = { name: "DraftKings", leagues: "NBA and MLB" };
  const BETR_WNBA = { name: "Betr", leagues: "WNBA" };

  it.each([
    ["one source names it", [DK], "Couldn't refresh DraftKings", "DraftKings · NBA and MLB"],
    ["two sources count them", [DK, BETR_WNBA], "Couldn't refresh 2 sources", "DraftKings · NBA and MLB\nBetr · WNBA"],
  ])("%s", (_case, failed, label, tip) => {
    expect(refreshGaps(failed)).toEqual({ label, tip });
  });
});
