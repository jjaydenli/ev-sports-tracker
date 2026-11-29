import { existsSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { type BoardRow, F, LEAGUE_ORDER } from "@/lib/board";
import {
  ALL,
  activePicks,
  allLabel,
  allState,
  available,
  chipLabel,
  type FacetKey,
  type Filters,
  filterMenus,
  leagueLogo,
  leagueTiles,
  flip,
  type MenuOption,
  NO_FILTERS,
  type Pick,
  passesFilters,
  pickCount,
  popupMatches,
  tick,
  unscoped,
} from "@/lib/filters";

function row(league: string, game: string, team: string, market: string): BoardRow {
  return { [F.league]: league, [F.game]: game, [F.team]: team, [F.market]: market };
}

const ROWS = [
  row("NBA", "LAL@BOS", "LAL", "points"),
  row("NBA", "LAL@BOS", "BOS", "points"),
  row("NBA", "LAL@BOS", "LAL", "rebounds"),
  // Fails both picks below (league and market), so it counts toward no option.
  row("NHL", "TOR@MTL", "TOR", "points"),
  row("NBA", "DAL@BKN", "DAL", "points"),
];

const PICKS: Filters = {
  ...NO_FILTERS,
  league: { except: false, set: new Set(["NBA"]) },
  market: { except: false, set: new Set(["NBA|points"]) },
};

describe("filterMenus counts", () => {
  // A row counts toward category k exactly when the only checks it fails are k's own picks.
  // Expected counts are hand-counted from ROWS and PICKS, not taken from a run.
  it.each<[FacetKey, Record<string, number>]>([
    // League pick skipped, market pick applies: the three NBA points rows.
    ["league", { NBA: 3, NHL: 0 }],
    // Market pick skipped, league pick applies: rebounds counts though it fails the market pick.
    ["market", { "NBA|points": 3, "NBA|rebounds": 1, "NHL|points": 0 }],
    ["team", { "NBA|LAL": 1, "NBA|BOS": 1, "NBA|DAL": 1, "NHL|TOR": 0 }],
    ["game", { "NBA|LAL@BOS": 2, "NBA|DAL@BKN": 1, "NHL|TOR@MTL": 0 }],
  ])("%s", (key, expected) => {
    const counts = Object.fromEntries(
      filterMenus(ROWS, PICKS, {}).options[key].map((option) => [option.value, option.count]),
    );
    expect(counts).toEqual(expected);
  });
});

describe("available", () => {
  it("lists an option with props left, or a picked one, and no other", () => {
    // DAL@BKN has only points. Rebounds is picked first, so it stays removable at 0.
    const picks: Filters = {
      ...NO_FILTERS,
      game: { except: false, set: new Set(["NBA|DAL@BKN"]) },
      market: { except: false, set: new Set(["NBA|rebounds"]) },
    };
    const listed = Object.fromEntries(
      filterMenus(ROWS, picks, {}).options.market.map((o) => [
        o.value,
        [o.count, available(o, picks.market)],
      ]),
    );
    expect(listed).toEqual({
      "NBA|points": [1, true],
      "NBA|rebounds": [0, true],
      "NHL|points": [0, false],
    });
  });
});

describe("popupMatches", () => {
  const options = filterMenus(
    [
      ...ROWS,
      row("WNBA", "DAL@LVA", "DAL", "points"),
      row("NBA", "LAL@BOS", "LAL", "pts+reb"),
    ],
    NO_FILTERS,
    {},
  ).options;
  const found = (key: FacetKey, query: string) =>
    options[key].filter((o) => popupMatches(o, query)).map((o) => o.value);

  it("reads a league word as a word start: nba is NBA, never WNBA", () => {
    // Hand-derived from the rows above: NBA has points and Pts + Reb, WNBA has points.
    expect(found("market", "nba").sort()).toEqual(
      ["NBA|points", "NBA|pts+reb", "NBA|rebounds"].sort(),
    );
    expect(found("market", "wnba")).toEqual(["WNBA|points"]);
  });

  it("needs every word: a league word and a name piece together", () => {
    expect(found("market", "nba poin")).toEqual(["NBA|points"]);
    expect(found("team", "wnba dal")).toEqual(["WNBA|DAL"]);
  });

  it("matches nothing for a word that is neither", () => {
    expect(found("market", "nba zzz")).toEqual([]);
  });
});

// ---- All row, picks, and a hide mode (board-filters-select-all) ----
// Every expected value below is hand-applied from the plan's locked decisions, not from a run.

const A = "NBA|LAL@BOS";
const B = "NBA|DAL@BKN";
const C = "NBA|NYK@MIA"; // a game that arrives after narrowing: in neither set
const gameRow = (value: string) => row("NBA", unscoped(value), "LAL", "points");
const withGames = (game: Pick): Filters => ({ ...NO_FILTERS, game });

describe("passesFilters follows the tab's mode", () => {
  // Decision 2: show mode keeps a new arrival out; hide mode lets it through.
  it.each<[string, Pick, Record<string, boolean>]>([
    ["show", { except: false, set: new Set([A]) }, { [A]: true, [B]: false, [C]: false }],
    ["hide", { except: true, set: new Set([A]) }, { [A]: false, [B]: true, [C]: true }],
  ])("%s", (_, game, expected) => {
    const passes = Object.fromEntries(
      [A, B, C].map((value) => [value, passesFilters(gameRow(value), withGames(game))]),
    );
    expect(passes).toEqual(expected);
  });
});

describe("tick", () => {
  it("toggles within the mode and resets to All only when the set empties", () => {
    // Decisions 1 and 2.
    const one = tick(ALL, A);
    expect(one).toEqual({ except: false, set: new Set([A]) });
    expect(tick({ except: true, set: new Set([A]) }, B)).toEqual({
      except: true,
      set: new Set([A, B]),
    });
    expect(tick(one, A)).toEqual(ALL);
    expect(tick({ except: true, set: new Set([A]) }, A)).toEqual(ALL);
  });

  it("picking every value on the board keeps the picks", () => {
    // Decision 1: both games of a 2-game board picked is not All, so a new arrival stays hidden.
    const both = tick(tick(ALL, A), B);
    expect(both).toEqual({ except: false, set: new Set([A, B]) });
    expect(passesFilters(gameRow(C), withGames(both))).toBe(false);
  });
});

describe("flip", () => {
  it("switches the mode and keeps the set; All stays All", () => {
    expect(flip({ except: false, set: new Set([A]) })).toEqual({ except: true, set: new Set([A]) });
    expect(flip({ except: true, set: new Set([A]) })).toEqual({ except: false, set: new Set([A]) });
    expect(flip(ALL)).toEqual(ALL);
  });
});

describe("allState", () => {
  it.each<[string, Pick, string]>([
    ["nothing picked", ALL, "all"],
    ["show", { except: false, set: new Set([A]) }, "mixed"],
    ["hide", { except: true, set: new Set([A]) }, "mixed"],
  ])("%s", (_, pick, expected) => {
    expect(allState(pick)).toBe(expected);
  });
});

describe("activePicks chips", () => {
  const GAMES = ["NBA|G1@H1", "NBA|G2@H2", "NBA|G3@H3"];
  const options = filterMenus(GAMES.map(gameRow), NO_FILTERS, {}).options;
  const chipsFor = (game: Pick) => activePicks(options, withGames(game));
  const after = (change: Partial<Filters>) => ({ ...withGames(ALL), ...change });
  const passes = (f: Filters) => GAMES.map((g) => passesFilters(gameRow(g), f));

  it("nothing picked: no chip", () => {
    expect(chipsFor(ALL)).toEqual([]);
  });

  it("show mode: one chip per pick; × unpicks it, the last × gives All", () => {
    const two = chipsFor({ except: false, set: new Set(GAMES.slice(0, 2)) });
    expect(two.map((c) => c.label)).toEqual(["G1 @ H1 (NBA)", "G2 @ H2 (NBA)"]);
    expect(passes(after(two[0].remove))).toEqual([false, true, false]);
    const [last] = chipsFor({ except: false, set: new Set([GAMES[0]]) });
    expect(after(last.remove).game).toEqual(ALL);
  });

  it("hide mode: Not chips; × shows the row again, the last × gives All", () => {
    const two = chipsFor({ except: true, set: new Set(GAMES.slice(0, 2)) });
    expect(two.map((c) => c.label)).toEqual(["Not G1 @ H1 (NBA)", "Not G2 @ H2 (NBA)"]);
    expect(passes(after(two[0].remove))).toEqual([true, false, true]);
    const [last] = chipsFor({ except: true, set: new Set([GAMES[0]]) });
    expect(after(last.remove).game).toEqual(ALL);
  });

  it("pickCount equals the number of chips", () => {
    // Decision 5: the (N), Clear all and the chip row read one count. A Leagues pick rides
    // along, so a count of tabs reads apart from a count of picks.
    for (const game of [
      ALL,
      { except: false, set: new Set(GAMES.slice(0, 2)) },
      { except: true, set: new Set(GAMES.slice(0, 2)) },
      { except: true, set: new Set([GAMES[0]]) },
    ]) {
      const f = { ...withGames(game), league: { except: false, set: new Set(["NBA"]) } };
      expect(pickCount(f), JSON.stringify([game.except, ...game.set])).toBe(
        activePicks(options, f).length,
      );
    }
  });
});

describe("allLabel follows the Leagues mode", () => {
  const leagues = filterMenus(
    [
      row("NBA", "A@B", "A", "points"),
      row("MLB", "C@D", "C", "hits"),
      row("WNBA", "E@F", "E", "points"),
    ],
    NO_FILTERS,
    {},
  ).options.league;

  it.each<[string, Pick, string]>([
    ["show", { except: false, set: new Set(["NBA"]) }, "All games in NBA"],
    ["hide", { except: true, set: new Set(["NBA"]) }, "All games in MLB, WNBA"],
  ])("%s", (_, league, expected) => {
    expect(allLabel("game", { ...NO_FILTERS, league }, leagues)).toBe(expected);
  });
});

describe("chipLabel names the league", () => {
  const options = filterMenus(
    [row("NBA", "LAL@BOS", "DAL", "points"), row("WNBA", "DAL@LVA", "DAL", "points")],
    NO_FILTERS,
    {},
  ).options;
  const label = (key: FacetKey, value: string) =>
    chipLabel(key, options[key].find((o) => o.value === value) as MenuOption);

  it("suffixes team, game and market; leaves a league bare", () => {
    // Decision 5: NBA and WNBA Points read apart.
    expect(label("market", "NBA|points")).toBe("Points (NBA)");
    expect(label("market", "WNBA|points")).toBe("Points (WNBA)");
    expect(label("game", "NBA|LAL@BOS")).toBe("LAL @ BOS (NBA)");
    expect(label("team", "NBA|DAL")).toBe("DAL (NBA)");
    expect(label("league", "NBA")).toBe("NBA");
  });
});

describe("leagueTiles", () => {
  // Hand-counted from ROWS + one KBL row under no picks: NBA 4, NHL 1, KBL 1. Every ordered
  // league keeps its place, 0 or not; KBL, outside LEAGUE_ORDER, comes last.
  it("keeps every ordered league in place, then the board's others", () => {
    const rows = [...ROWS, row("KBL", "SEO@BUS", "SEO", "points")];
    const tiles = leagueTiles(filterMenus(rows, NO_FILTERS, {}).options.league);
    expect(tiles.map((o) => [o.value, o.count])).toEqual([
      ["NFL", 0],
      ["NBA", 4],
      ["MLB", 0],
      ["NHL", 1],
      ["WNBA", 0],
      ["KBL", 1],
    ]);
  });
});

describe("leagueLogo", () => {
  it("has a file for every ordered league, and none for others", () => {
    const missing = LEAGUE_ORDER.filter(
      (lg) => !existsSync(`public${leagueLogo(lg)}`),
    );
    expect(missing, "leagues with no logo file in public/leagues").toEqual([]);
    expect(leagueLogo("KBL")).toBeNull();
  });
});
