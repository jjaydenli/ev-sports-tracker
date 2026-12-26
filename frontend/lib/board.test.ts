import { afterEach, describe, expect, it, vi } from "vitest";

import {
  BETR,
  type Book,
  F,
  type LatestRun,
  PRICED_BOOKS,
  REVALIDATE_SECONDS,
  type RunOutcome,
  bookChance,
  bookLine,
  bookTip,
  emptyCause,
  failedSources,
  fetchBoard,
  formatList,
  formatPacificTime,
  hitHeaderTip,
  hitWarning,
  lineSourceWords,
  pickLine,
  refreshGaps,
  rowId,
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

  it("names both sides on a coin flip", () => {
    expect(pickLine({ [F.side]: "O/U", [F.line]: 4.5 })).toBe("O/U 4.5");
  });

  it("shows only the line when the side is missing", () => {
    expect(pickLine({ [F.line]: 6.5 })).toBe("6.5");
  });
});

describe("rowId", () => {
  const prop = {
    [F.league]: "NBA",
    [F.player]: "Kris Dunn",
    [F.market]: "assists",
    [F.line]: 4.5,
    [F.side]: "over",
    [F.evPct]: 1.2,
    [F.isLive]: false,
  };

  it("stays the same when a refresh moves the price or the game goes live", () => {
    expect(rowId({ ...prop, [F.evPct]: 3.4, [F.isLive]: true })).toBe(rowId(prop));
  });

  it.each([
    [F.league, "WNBA"],
    [F.player, "Anthony Davis"],
    [F.market, "blocks"],
    [F.line, 5.5],
    [F.side, "under"],
  ])("differs for another %s", (key, value) => {
    expect(rowId({ ...prop, [key]: value })).not.toBe(rowId(prop));
  });
});

describe("hitHeaderTip", () => {
  // -120 implies 120 / 220 = 54.5454...%, shown to two places.
  it("states Betr's payout and breakeven from the lowest breakeven on the board", () => {
    const rows = [{ [F.betrBreakevenPct]: 57.1 }, { [F.betrBreakevenPct]: 54.5455 }];
    expect(hitHeaderTip(rows)).toBe("Betr pays -120 · breakeven 54.55%");
  });

  it("has no tip when no row carries a breakeven", () => {
    expect(hitHeaderTip([{}])).toBeUndefined();
  });
});

const [DK, FD, SCORE_BET] = PRICED_BOOKS as [Book, Book, Book];

describe("bookLine", () => {
  const DOSUNMU_PTS_AST = {
    [F.line]: 21.5,
    [F.dkOver]: -130,
    [F.dkUnder]: 100,
    [F.ladderRungs]: {
      DraftKings: [
        { line: 19.5, over_odds: -225, under_odds: null, nearest: true },
        { line: 24.5, over_odds: 150, under_odds: null, nearest: false },
      ],
      FanDuel: [
        { line: 19.5, over_odds: -270, under_odds: null, nearest: false },
        { line: 22.5, over_odds: -114, under_odds: -114, nearest: true },
      ],
      ESPN: [
        { line: 19.5, over_odds: -240, under_odds: null, nearest: false },
        { line: 22.5, over_odds: -110, under_odds: -120, nearest: true },
      ],
    },
  };

  it("marks no gap on a price at Betr's line", () => {
    expect(bookLine(DOSUNMU_PTS_AST, DK)).toEqual({
      gapLine: null,
      prices: { over: -130, under: 100 },
    });
  });

  it("finds theScore Bet's marked rung under its data name", () => {
    expect(bookLine(DOSUNMU_PTS_AST, SCORE_BET)).toEqual({
      gapLine: 22.5,
      prices: { over: -110, under: -120 },
    });
  });

  it("has nothing for a book with no price and no rung, or a board without the mark", () => {
    expect(bookLine({ [F.line]: 21.5, [F.ladderRungs]: {} }, FD)).toBeNull();
    expect(bookLine({ [F.line]: 21.5 }, FD)).toBeNull();
    const unmarked = { FanDuel: [{ line: 22.5, over_odds: -114, under_odds: -114 }] };
    expect(bookLine({ [F.line]: 21.5, [F.ladderRungs]: unmarked }, FD)).toBeNull();
  });
});

describe("bookTip", () => {
  const row = { [F.line]: 20.5 };

  it("says a different line is the nearest one to Betr's", () => {
    const gap = { gapLine: 21.5, prices: { over: -125, under: -106 } };
    expect(bookTip(row, gap)).toBe("Nearest line to 20.5");
  });

  it("adds only the vig at Betr's line, and nothing when it is unknown", () => {
    const impliedPctAtMinus110 = (110 / 210) * 100;
    const vig = (2 * impliedPctAtMinus110 - 100).toFixed(1);
    const bothSides = { gapLine: null, prices: { over: -110, under: -110 } };
    expect(bookTip(row, bothSides)).toBe(`${vig}% vig`);
    expect(bookTip(row, { gapLine: null, prices: { over: -290, under: null } })).toBeNull();
  });
});

describe("bookChance", () => {
  const row = {
    [F.line]: 4.5,
    [F.hitPctByBook]: { DraftKings: 74.2, ESPN: 76.8 },
  };
  const atLine = { gapLine: null, prices: { over: -300, under: 240 } };
  const gap = { gapLine: 5.5, prices: { over: -132, under: 100 } };

  it("calls only a gap book's chance an estimate, and says when a book has none", () => {
    expect(bookChance(row, DK, atLine)).toBe("74.2% at 4.5");
    expect(bookChance(row, SCORE_BET, gap)).toBe("est. 76.8% at 4.5");
    expect(bookChance(row, FD, gap)).toBe("no estimate at 4.5");
  });

  it("stays blank on a board scraped before the field existed", () => {
    expect(bookChance({ [F.line]: 4.5 }, FD, gap)).toBe("");
  });
});

describe("hitWarning", () => {
  const DERRICK_WHITE = {
    [F.line]: 7.5,
    [F.dkOver]: -290,
    [F.fdOver]: -102,
    [F.fdUnder]: -130,
    [F.espnOver]: -500,
    [F.hitPctByBook]: { DraftKings: 69.49, FanDuel: 47.18, ESPN: 78.86 },
  };
  const BURRIES_TWO_PRICES_ONE_CHANCE = {
    [F.line]: 18.5,
    [F.hitPctByBook]: { FanDuel: 55.89 },
    [F.ladderRungs]: {
      FanDuel: [{ line: 19.5, over_odds: -108, under_odds: -122, nearest: true }],
      ESPN: [{ line: 19.5, over_odds: -120, under_odds: null, nearest: true }],
    },
  };
  const WATSON_ONE_BOOK = {
    [F.line]: 21.5,
    [F.hitPctByBook]: { DraftKings: 55.51 },
    [F.ladderRungs]: {
      DraftKings: [{ line: 20.5, over_odds: -125, under_odds: -105, nearest: true }],
    },
  };
  const KUMINGA_LINES_DIFFER = {
    [F.line]: 15.5,
    [F.hitPctByBook]: { FanDuel: 57.1, ESPN: 59.11 },
    [F.ladderRungs]: {
      FanDuel: [{ line: 16.5, over_odds: -110, under_odds: -120, nearest: true }],
      ESPN: [{ line: 14.5, over_odds: -250, under_odds: null, nearest: true }],
    },
  };

  it("gives the lowest and highest chance when books disagree", () => {
    expect(hitWarning(DERRICK_WHITE)).toBe("Sportsbooks disagree: 47% to 79%.");
  });

  it.each([
    { high: 70.1, low: 60.1, warns: false },
    { high: 66.4, low: 56.4, warns: false },
    { high: 70.11, low: 60.1, warns: true },
  ])("warns only over 10 points apart: $high and $low", ({ high, low, warns }) => {
    const row = { ...DERRICK_WHITE, [F.hitPctByBook]: { DraftKings: high, FanDuel: low } };
    expect(hitWarning(row) !== null).toBe(warns);
  });

  it("warns when a third of the sportsbooks or fewer show a price", () => {
    expect(hitWarning(WATSON_ONE_BOOK)).toBe("Priced by only 1 of 3 sportsbooks.");
  });

  it("counts the prices shown, not the chances used", () => {
    expect(hitWarning(BURRIES_TWO_PRICES_ONE_CHANCE)).toBeNull();
  });

  it("trusts different nearest lines whose chances agree at Betr's line", () => {
    expect(hitWarning(KUMINGA_LINES_DIFFER)).toBeNull();
  });

  it("stays quiet on a board scraped before the chances existed", () => {
    expect(hitWarning({ ...DERRICK_WHITE, [F.hitPctByBook]: undefined })).toBeNull();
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
});

describe("lineSourceWords", () => {
  it("names the row's own book for a milestone source", () => {
    const row = { [F.lineSource]: "milestone_interpolated", [F.sharpBooks]: ["FanDuel"] };
    expect(lineSourceWords(row)).toBe(
      "Fair price at Betr's number, estimated from FanDuel's milestone odds (e.g. 25+) either side of it",
    );
  });

  it("names every averaged book by its display name", () => {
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
