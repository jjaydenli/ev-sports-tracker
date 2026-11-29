import {
  type BoardRow,
  bool,
  F,
  LEAGUE_ORDER,
  leagueOf,
  MARKET_ORDER,
  marketWords,
  matchup,
  matchupNames,
  orderRank,
  str,
  type TeamNames,
  teamNamesFor,
} from "@/lib/board";
import { startsWord } from "@/lib/search";

export type GameState = "all" | "pre" | "live";

/** The Filters popup's tabs. Each opens on All; a click picks a row. */
export type FacetKey = "league" | "game" | "team" | "market";

/**
 * One tab's picks. `set` holds the picked rows; `except` says whether they are the only rows
 * shown (`false`, the default) or the rows hidden (`true`), so a new arrival stays hidden in
 * the first and shows in the second. An empty set is All, whatever the mode.
 */
export type Pick = { except: boolean; set: ReadonlySet<string> };

export type Filters = {
  plusEvOnly: boolean;
  gameState: GameState;
  /** What was typed in the search box: filters live by player and team, no pick needed. */
  text: string;
} & Record<FacetKey, Pick>;

export const NONE: ReadonlySet<string> = new Set();

/** Nothing picked: the tab filters nothing. */
export const ALL: Pick = { except: false, set: NONE };

export const NO_FILTERS: Filters = {
  plusEvOnly: false,
  league: ALL,
  gameState: "all",
  market: ALL,
  game: ALL,
  team: ALL,
  text: "",
};

/** Whether a value's row is picked: its checkbox, in either mode. */
export function picked(pick: Pick, value: string): boolean {
  return pick.set.has(value);
}

/** Whether a tab lets a value through: picked in show mode, unpicked in hide mode. */
export function shows(pick: Pick, value: string): boolean {
  return pick.except !== pick.set.has(value);
}

/** The tab after one row is picked or unpicked. The mode stays; an emptied set is All. */
export function tick(pick: Pick, value: string): Pick {
  const set = new Set(pick.set);
  if (!set.delete(value)) set.add(value);
  return set.size ? { except: pick.except, set } : ALL;
}

/** The tab with its picks read the other way: shown becomes hidden. All stays All. */
export function flip(pick: Pick): Pick {
  return pick.set.size ? { except: !pick.except, set: pick.set } : pick;
}

/** What the All row shows: ticked when nothing is picked, – when something is. */
export function allState(pick: Pick): "all" | "mixed" {
  return pick.set.size ? "mixed" : "all";
}

export type Facet = {
  /** The menu button with nothing picked, the phone sheet's title, the search heading. */
  title: string;
  /** "2 markets", "Showing all markets", "No market matches …". */
  one: string;
  /** The search box's placeholder; a menu without one has no search. */
  search?: string;
  /**
   * What a pick stores, and the values a row passes on. Each carries the league, so NBA Points
   * is not NHL Points.
   */
  values: (row: BoardRow) => string[];
  /** `value` is one of the row's `values` (a row can stand for two teams). */
  name: (row: BoardRow, names: TeamNames, value: string) => string;
  /** More text the search matches beyond `name`, never shown. */
  alsoSearch?: (row: BoardRow, names: TeamNames, value: string) => string;
  /** Order within a league (leagues themselves follow LEAGUE_ORDER); ties go A–Z by name. */
  rank: (row: BoardRow) => number;
  /** Tag in-progress options LIVE. */
  showsLive?: boolean;
  /**
   * A short, fixed list shown as tiles: no search, no All row (no ring on any tile is All), and
   * the list is `leagueTiles`, so an empty league still shows.
   */
  tiles?: boolean;
};

/** "NBA|LAL" for a row's league and a code or name: the shape every facet's value takes. */
function scoped(row: BoardRow, part: string | null): string[] {
  return part === null ? [] : [`${leagueOf(row)}|${part}`];
}

/** The part of a value after its league: "LAL" from "NBA|LAL". */
export function unscoped(value: string): string {
  return value.slice(value.indexOf("|") + 1);
}

export const FACETS: Record<FacetKey, Facet> = {
  league: {
    title: "Leagues",
    one: "league",
    tiles: true,
    values: (row) => (leagueOf(row) ? [leagueOf(row)] : []),
    name: leagueOf,
    rank: () => 0,
  },
  game: {
    title: "Games",
    one: "game",
    search: "Search games",
    values: (row) => scoped(row, str(row, F.game)),
    name: (row) => matchup(row).map((part) => part.text).join(""),
    alsoSearch: matchupNames,
    rank: () => 0,
    showsLive: true,
  },
  team: {
    title: "Teams",
    one: "team",
    search: "Search teams",
    // A team pick reaches that team's own players, not their opponents.
    values: (row) => scoped(row, str(row, F.team)),
    // An old API sends no team_names: the code stands in for the name.
    name: (row, names, value) => teamNamesFor(names, row, unscoped(value))[0] ?? unscoped(value),
    alsoSearch: (row, names, value) =>
      [unscoped(value), ...teamNamesFor(names, row, unscoped(value))].join(" "),
    rank: () => 0,
  },
  market: {
    title: "Markets",
    one: "market",
    search: "Search markets",
    values: (row) => scoped(row, str(row, F.market)),
    name: (row) => marketWords(str(row, F.market)),
    rank: (row) => orderRank(MARKET_ORDER[leagueOf(row)], str(row, F.market) ?? ""),
  },
};

export const FACET_KEYS = Object.keys(FACETS) as FacetKey[];

/** The change that resets every tab to All: what Clear all does. */
export const NO_PICKS = Object.fromEntries(FACET_KEYS.map((key) => [key, ALL])) as Record<
  FacetKey,
  Pick
>;

/** Picks across the tabs, one chip each: the Filters button's (N), and whether Clear all shows. */
export function pickCount(f: Filters): number {
  return FACET_KEYS.reduce((sum, key) => sum + f[key].set.size, 0);
}

/** The +EV only and game state toggles: the filters outside the popup and the search box. */
function passesToggles(row: BoardRow, f: Filters): boolean {
  return (
    (!f.plusEvOnly || bool(row, F.plusEv)) &&
    (f.gameState === "all" || (f.gameState === "live") === bool(row, F.isLive))
  );
}

/**
 * Whether a row passes one tab: the tab shows one of its values. A row with no value for the
 * tab passes hide mode and fails show mode.
 */
function passesPicks(row: BoardRow, f: Filters, key: FacetKey): boolean {
  const pick = f[key];
  if (!pick.set.size) return true;
  const values = FACETS[key].values(row);
  return values.length ? values.some((value) => shows(pick, value)) : pick.except;
}

/** Whether a row passes every filter but the search text. */
export function passesFilters(row: BoardRow, f: Filters): boolean {
  return passesToggles(row, f) && FACET_KEYS.every((key) => passesPicks(row, f, key));
}

/** One choice in a filter menu. `count` honours every other active filter except the text. */
export type MenuOption = {
  value: string;
  league: string;
  name: string;
  /** Lower-case text the menu's search box matches: `name` plus the facet's `alsoSearch`. */
  search: string;
  rank: number;
  live: boolean;
  count: number;
};

/** Props left under the other tabs, or picked here; the rest are unlisted. */
export function available(option: MenuOption, pick: Pick): boolean {
  return option.count > 0 || picked(pick, option.value);
}

/**
 * Whether a popup search matches an option: every typed word is a piece of its name (or team and
 * game names) or starts a word of its league, so `nba` finds NBA's options but not WNBA's.
 */
export function popupMatches(option: MenuOption, query: string): boolean {
  const league = option.league.toLowerCase();
  return query
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => option.search.includes(word) || startsWord(league, word) >= 0);
}

/** Every popup category's choices, and what its "All …" row counts. */
export type FilterMenus = {
  /** One choice per distinct value on the board, leagues in LEAGUE_ORDER. */
  options: Record<FacetKey, MenuOption[]>;
};

/**
 * The popup's choices and counts, in one pass over the rows. A category counts the rows that
 * pass every filter but its own picks; the search text applies only on the board.
 */
export function filterMenus(rows: BoardRow[], filters: Filters, names: TeamNames): FilterMenus {
  const byValue = Object.fromEntries(
    FACET_KEYS.map((key) => [key, new Map<string, MenuOption>()]),
  ) as Record<FacetKey, Map<string, MenuOption>>;
  for (const row of rows) {
    const toggles = passesToggles(row, filters);
    const failed = FACET_KEYS.filter((key) => !passesPicks(row, filters, key));
    for (const key of FACET_KEYS) {
      // Counts toward k when nothing fails, or k's own picks are all that fail.
      const counts = toggles && (!failed.length || (failed.length === 1 && failed[0] === key));
      const facet = FACETS[key];
      for (const value of facet.values(row)) {
        let option = byValue[key].get(value);
        if (!option) {
          const name = facet.name(row, names, value);
          option = {
            value,
            league: leagueOf(row),
            name,
            search: `${name} ${facet.alsoSearch?.(row, names, value) ?? ""}`.toLowerCase(),
            rank: facet.rank(row),
            live: false,
            count: 0,
          };
          byValue[key].set(value, option);
        }
        if (facet.showsLive && bool(row, F.isLive)) option.live = true;
        if (counts) option.count += 1;
      }
    }
  }
  const options = Object.fromEntries(
    FACET_KEYS.map((key) => [
      key,
      [...byValue[key].values()].sort(
        (a, b) =>
          orderRank(LEAGUE_ORDER, a.league) - orderRank(LEAGUE_ORDER, b.league) ||
          a.league.localeCompare(b.league) ||
          a.rank - b.rank ||
          a.name.localeCompare(b.name),
      ),
    ]),
  ) as Record<FacetKey, MenuOption[]>;
  return { options };
}

/** A league's logo in `public/leagues/`, or null for a league outside LEAGUE_ORDER (no file). */
export function leagueLogo(league: string): string | null {
  return LEAGUE_ORDER.includes(league) ? `/leagues/${league.toLowerCase()}.png` : null;
}

/**
 * The Leagues tab's tiles: every league in LEAGUE_ORDER, on the board or not, then any other
 * league on the board. Fixed places, never sorted by counts: a league with no props stays where
 * it is, greyed, so a returning user finds each one where it was.
 */
export function leagueTiles(leagues: readonly MenuOption[]): MenuOption[] {
  const missing = LEAGUE_ORDER.filter((lg) => !leagues.some((o) => o.value === lg));
  const blank = (lg: string): MenuOption => ({
    value: lg,
    league: lg,
    name: lg,
    search: lg.toLowerCase(),
    rank: 0,
    live: false,
    count: 0,
  });
  return [...leagues, ...missing.map(blank)].sort(
    (a, b) => orderRank(LEAGUE_ORDER, a.value) - orderRank(LEAGUE_ORDER, b.value),
  );
}

/** "22 live · 345 pre-game · 0 +EV", counted over the rows that match. */
export function breakdown(props: readonly { row: BoardRow }[]): string {
  let live = 0;
  let plusEv = 0;
  for (const { row } of props) {
    if (bool(row, F.isLive)) live += 1;
    if (bool(row, F.plusEv)) plusEv += 1;
  }
  return `${live} live · ${props.length - live} pre-game · ${plusEv} +EV`;
}

/** What a row reads as on its chip: "NBA", "BKN @ DAL (NBA)", "DAL (NBA)", "Points (NBA)". */
export function chipLabel(key: FacetKey, option: MenuOption): string {
  if (key === "league") return option.name;
  return `${key === "team" ? unscoped(option.value) : option.name} (${option.league})`;
}

/**
 * The popup's "everything" row: "All markets", "All markets in NBA, NHL", "All live markets in
 * NBA, NHL", and "All markets in 3 leagues" past two leagues. Games, teams and markets follow
 * the leagues the Leagues tab shows (`leagues`: its options, in LEAGUE_ORDER), and the game
 * state when it narrows.
 */
export function allLabel(key: FacetKey, f: Filters, leagues: readonly MenuOption[]): string {
  const noun = `${FACETS[key].one}s`;
  const state = f.gameState === "live" ? "live " : f.gameState === "pre" ? "pre-game " : "";
  const on = leagues.filter((o) => shows(f.league, o.value)).map((o) => o.value);
  if (key === "league" || !f.league.set.size || !on.length || on.length === leagues.length) {
    return `All ${state}${noun}`;
  }
  return on.length > 2
    ? `All ${state}${noun} in ${on.length} leagues`
    : `All ${state}${noun} in ${on.join(", ")}`;
}

export type Chip = {
  id: string;
  label: string;
  /** The change that takes this chip off: unpicks its row, or resets its tab after the last. */
  remove: Partial<Filters>;
};

/**
 * Every pick, as a chip: `LAL @ BOS (NBA)`, or `Not LAL @ BOS (NBA)` in hide mode. +EV only and
 * the game state get none: their toggles in the bar already show them.
 */
export function activePicks(options: Record<FacetKey, MenuOption[]>, filters: Filters): Chip[] {
  return FACET_KEYS.flatMap((key) => {
    const pick = filters[key];
    return [...pick.set].map((value): Chip => {
      const option = options[key].find((o) => o.value === value);
      const name = option ? chipLabel(key, option) : unscoped(value);
      return {
        id: `${key}:${value}`,
        label: pick.except ? `Not ${name}` : name,
        remove: { [key]: tick(pick, value) },
      };
    });
  });
}
