import boardFields from "./board-fields.json";
import booksJson from "./books.json";
import lineSourceWordsJson from "./line-source-words.json";
import marketWordsJson from "./market-words.json";

/**
 * Engine row keys the page renders, by the name the page uses. The keys themselves live
 * once, in board-fields.json, which a backend test checks against a real engine row.
 */
export const F = boardFields;

/** The product's name: tab title, page heading, error page. */
export const SITE_NAME = "AlphaOdds";

/** The header's GitHub button. */
export const SOURCE_URL = "https://github.com/jjaydenli/ev-sports-tracker";

/** One EV row as the engine wrote it. Rows are read only through {@link F}. */
export type BoardRow = Record<string, unknown>;

export type RunOutcome = "ok" | "empty" | "failed";

export type SourceHealth = {
  status: string | null;
  reason: string | null;
  prop_count: number | null;
  requests: number | null;
  blocked_requests: number | null;
};

export type Board = {
  run_id: string;
  generated_at: string;
  props: BoardRow[];
};

export type LatestRun = {
  run_id: string;
  generated_at: string;
  outcome: RunOutcome;
  exit_code: number;
  sources: Record<string, SourceHealth>;
};

export type BoardResponse = {
  board: Board | null;
  latest_run: LatestRun | null;
  // Absent until the API is redeployed; search then matches team codes only.
  team_names?: TeamNames;
};

/** League -> team code -> full names, from the API (backend `TEAMS_BY_LEAGUE`). */
export type TeamNames = Record<string, Record<string, string[]>>;

export const REVALIDATE_SECONDS = 300;

/**
 * True when the page is the local board: `npm run dev` at the repo root sets `BOARD_LOCAL=1`.
 * Server-side only (no `NEXT_PUBLIC_` prefix), so the live board's bundle never reads it.
 */
export function isLocalBoard(): boolean {
  return process.env.BOARD_LOCAL === "1";
}

/**
 * Fetch the whole board. Throws on any failure: under ISR a thrown render keeps serving
 * the last good page, where a rendered error state would be cached in its place. The local
 * board never caches, so a finished run shows on the next render.
 */
export async function fetchBoard(): Promise<BoardResponse> {
  const apiUrl = process.env.BOARD_API_URL;
  if (!apiUrl) {
    throw new Error(
      "BOARD_API_URL is not set. For the local board, run `npm run dev` at the repo root; " +
        "to read another board API, set BOARD_API_URL to its URL.",
    );
  }
  const response = await fetch(`${apiUrl.replace(/\/+$/, "")}/api/board`, {
    next: { revalidate: isLocalBoard() ? 0 : REVALIDATE_SECONDS },
  });
  if (!response.ok) {
    throw new Error(`board API returned HTTP ${response.status}`);
  }
  return (await response.json()) as BoardResponse;
}

export function num(row: BoardRow, key: string): number | null {
  const value = row[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function str(row: BoardRow, key: string): string | null {
  const value = row[key];
  return typeof value === "string" && value !== "" ? value : null;
}

export function bool(row: BoardRow, key: string): boolean {
  return row[key] === true;
}

/**
 * The row's league, upper-cased: the key every menu groups by and team names are looked
 * up under, so a stray "nba" joins NBA instead of forming its own group. "" when unset.
 */
export function leagueOf(row: BoardRow): string {
  return (str(row, F.league) ?? "").toUpperCase();
}

export function rowId(row: BoardRow): string {
  return JSON.stringify([leagueOf(row), row[F.player], row[F.market], row[F.line], row[F.side]]);
}

export const DASH = "–";

export function formatOdds(value: number | null): string {
  if (value === null) return DASH;
  return value > 0 ? `+${value}` : `${value}`;
}

export function formatPct(value: number | null, digits = 1): string {
  return value === null ? DASH : `${value.toFixed(digits)}%`;
}

/** "+1.30%": a signed percent, for EV. */
export function formatSignedPct(value: number | null, digits = 2): string {
  if (value === null) return DASH;
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}%`;
}

/**
 * A probability (0–100) as American odds: 54.55 → −120, 47.62 → +110. The page's twin of
 * the backend's `implied_to_american`, which it cannot call.
 */
export function pctToAmerican(pct: number | null): number | null {
  if (pct === null || pct <= 0 || pct >= 100) return null;
  return Math.round(pct >= 50 ? (-100 * pct) / (100 - pct) : (100 * (100 - pct)) / pct);
}

/** American odds as the probability (0–100) they imply, vig included: −135 → 57.45. */
export function americanToPct(odds: number | null): number | null {
  if (odds === null || odds === 0) return null;
  return odds < 0 ? (100 * -odds) / (-odds + 100) : (100 * 100) / (odds + 100);
}

/** A two-way price's hold (the book's margin), in points; null when a side is missing. */
export function holdPct(over: number | null, under: number | null): number | null {
  const o = americanToPct(over);
  const u = americanToPct(under);
  return o === null || u === null ? null : o + u - 100;
}

/** Hit % minus Betr's breakeven, in points: the edge the colour grades and EV % states. */
export function edgePts(row: BoardRow): number | null {
  const hit = num(row, F.hitPct);
  const breakeven = num(row, F.betrBreakevenPct);
  return hit === null || breakeven === null ? null : hit - breakeven;
}

/** Hit % fill step: above breakeven green (under 1 pt, under 2.5, beyond); within 1 pt below,
 * orange ("near"); further below, or unpriced, no fill. Red is kept for under picks and LIVE. */
export type EdgeStep = "e3" | "e2" | "e1" | "near" | null;

export function edgeStep(edge: number | null): EdgeStep {
  if (edge === null || edge <= -1) return null;
  if (edge <= 0) return "near";
  if (edge < 1) return "e1";
  if (edge < 2.5) return "e2";
  return "e3";
}

// ---- books ----

export type FieldName = keyof typeof F;

/** One sportsbook or DFS app. Books with `over`/`under` get a price column. */
export type Book = {
  /** Source key prefix in run health (`dk` in `dk:NBA`). */
  key: string;
  name: string;
  /** The name the engine writes into `sharp_books`, when it differs from `name`. */
  sharpName?: string;
  /** Path under `public/`; the monogram stands in when null. */
  logo: string | null;
  monogram?: string;
  over?: FieldName;
  under?: FieldName;
};

/** The book registry, in column order. */
export const BOOKS = booksJson as Book[];

export const PRICED_BOOKS = BOOKS.filter((book) => book.over && book.under);

function bookByKey(key: string): Book | undefined {
  return BOOKS.find((book) => book.key === key);
}

export const BETR = bookByKey("betr") as Book;

/** "dk:NBA" → "DraftKings"; unknown sources fall back to the raw key. */
export function sourceBookName(sourceKey: string): string {
  return bookByKey(sourceKey.split(":")[0])?.name ?? sourceKey;
}

export function emptyCause(run: LatestRun | null, app: Book): string | null {
  if (run?.outcome !== "empty") return null;
  const ok = (book: Book) =>
    Object.entries(run.sources).some(
      ([key, health]) => key.split(":")[0] === book.key && health.status === "ok",
    );
  if (!ok(app)) return `No ${app.name} props right now`;
  if (!PRICED_BOOKS.some(ok)) return "No book lines posted";
  return `No book lines match ${app.name}'s props`;
}

export type FailedSource = { name: string; leagues: string };

export function refreshGaps(failed: FailedSource[]): { label: string; tip: string } {
  const what = failed.length === 1 ? failed[0].name : `${failed.length} sources`;
  return {
    label: `Couldn't refresh ${what}`,
    tip: failed.map(({ name, leagues }) => `${name} · ${leagues}`).join("\n"),
  };
}

export function failedSources(run: LatestRun | null, app: Book): FailedSource[] {
  if (run?.outcome !== "ok") return [];
  const priced = new Set(PRICED_BOOKS.map((book) => book.key));
  const entries = Object.entries(run.sources)
    .map(([key, health]) => {
      const [source, league] = key.split(":");
      return { source, league, status: health.status };
    })
    .filter((e) => e.source === app.key || priced.has(e.source));
  const withProps = new Set(
    entries.filter((e) => e.source === app.key && e.status === "ok").map((e) => e.league),
  );
  const failed = new Map<string, string[]>();
  for (const { source, league, status } of entries) {
    if (status !== "failed" || (source !== app.key && !withProps.has(league))) continue;
    failed.set(source, [...(failed.get(source) ?? []), league]);
  }
  const keys = BOOKS.map((book) => book.key);
  const byLeague = (a: string, b: string) => orderRank(LEAGUE_ORDER, a) - orderRank(LEAGUE_ORDER, b);
  return [...failed]
    .sort(([a], [b]) => orderRank(keys, a) - orderRank(keys, b))
    .map(([source, leagues]) => ({
      name: sourceBookName(source),
      leagues: formatList(leagues.sort(byLeague)),
    }));
}

/** A `sharp_books` entry ("ESPN") as its display name ("theScore Bet"). */
export function sharpBookName(sharpName: string): string {
  return BOOKS.find((book) => book.sharpName === sharpName)?.name ?? sharpName;
}

export type Prices = { over: number | null; under: number | null };

export function bookPrices(row: BoardRow, book: Book): Prices {
  return {
    over: book.over ? num(row, F[book.over]) : null,
    under: book.under ? num(row, F[book.under]) : null,
  };
}

export function hasPrices({ over, under }: Prices): boolean {
  return over !== null || under !== null;
}

const sharpKey = (book: Book) => book.sharpName ?? book.name;

type Rung = {
  line: number;
  over_odds: number;
  under_odds: number | null;
  nearest?: boolean;
};

export type BookLine = { gapLine: number | null; prices: Prices };

export function bookLine(row: BoardRow, book: Book): BookLine | null {
  const prices = bookPrices(row, book);
  if (hasPrices(prices)) return { gapLine: null, prices };
  const ladders = row[F.ladderRungs] as Record<string, Rung[]> | undefined;
  const rung = ladders?.[sharpKey(book)]?.find(({ nearest }) => nearest);
  if (!rung) return null;
  return { gapLine: rung.line, prices: { over: rung.over_odds, under: rung.under_odds } };
}

// ---- words ----

export function formatList(items: readonly string[]): string {
  if (items.length < 3) return items.join(" and ");
  return `${items.slice(0, -1).join(", ")}, and ${items.at(-1)}`;
}

/** Web label per market key; a backend test checks every canonical market has one. */
const MARKET_WORDS: Record<string, string> = marketWordsJson;

/**
 * Search-only shorthand, never shown: alias → market key. Only established shorthand naming
 * exactly one combo whose label does not already hold it, and only on request. Never "tb",
 * which is Tampa Bay's code.
 */
export const MARKET_ALIASES: Readonly<Record<string, string>> = {
  pra: "pra",
  stocks: "stl+blk",
  hrr: "h+r+rbi",
};

/**
 * Filter menus list leagues in this order, by US popularity, so each keeps its place for a
 * returning user; any other league follows, A–Z.
 */
export const LEAGUE_ORDER: readonly string[] = ["NFL", "NBA", "MLB", "NHL", "WNBA"];

/**
 * Each league's markets in the filter menu, by market key; any other market follows, A–Z.
 * Fixed rather than by prop count, so the list does not reshuffle on every refresh.
 */
export const MARKET_ORDER: Readonly<Record<string, readonly string[]>> = {
  NBA: ["points", "rebounds", "assists", "pra", "pts+reb", "pts+ast", "reb+ast", "threes"],
  MLB: ["hits"],
};

/** A value's place in one of the orders above; unlisted values all tie, after the listed ones. */
export function orderRank(order: readonly string[] | undefined, value: string): number {
  const i = order?.indexOf(value) ?? -1;
  return i < 0 ? Number.MAX_SAFE_INTEGER : i;
}

/** "pts+reb" → "Pts + Reb"; an unknown market shows its raw key. */
export function marketWords(market: string | null): string {
  if (market === null) return DASH;
  return MARKET_WORDS[market] ?? market;
}

const LINE_SOURCE_WORDS: Record<string, string> = lineSourceWordsJson;

function sharpBooks(row: BoardRow): string[] {
  const value = row[F.sharpBooks];
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

/** Where the fair price came from, in words; an unknown source shows its raw key. */
export function lineSourceWords(row: BoardRow): string {
  const source = str(row, F.lineSource);
  if (source === null) return DASH;
  const books = formatList(sharpBooks(row).map(sharpBookName)) || "sportsbooks";
  return LINE_SOURCE_WORDS[source]?.replace("{books}", books) ?? source;
}

const SIDE_WORDS: Record<string, string> = { over: "Over", under: "Under" };

/** "Under 6.5": the pick's side spelled out and Betr's line. */
export function pickLine(row: BoardRow): string {
  const side = str(row, F.side);
  const word = side === null ? "" : (SIDE_WORDS[side] ?? side);
  return `${word} ${num(row, F.line) ?? DASH}`.trim();
}

/**
 * The Hit % header's tip: Betr's payout and breakeven, once, since they are the same on
 * every board row. The lowest breakeven is the standard one; a flat line only raises it.
 */
export function hitHeaderTip(rows: BoardRow[]): string | undefined {
  const pcts = rows.map((row) => num(row, F.betrBreakevenPct)).filter((p) => p !== null);
  if (pcts.length === 0) return undefined;
  const pct = Math.min(...pcts);
  return `Betr pays ${formatOdds(pctToAmerican(pct))} · breakeven ${formatPct(pct, 2)}`;
}

export type MatchupPart = { text: string; own: boolean };

/**
 * "PHI@CHI" with the player's team marked: [PHI (own), " @ ", CHI]. Falls back to the raw
 * game when it has no "@", and to the league when there is no game.
 */
export function matchup(row: BoardRow): MatchupPart[] {
  const game = str(row, F.game);
  if (game === null) return [{ text: leagueOf(row), own: false }];
  const sides = game.split("@");
  if (sides.length !== 2) return [{ text: game, own: false }];
  const team = str(row, F.team);
  const [away, home] = sides.map((s) => s.trim());
  return [
    { text: away, own: away === team },
    { text: " @ ", own: false },
    { text: home, own: home === team },
  ];
}

/**
 * A team code's full names in the row's own league (NBA PHI is the 76ers, MLB PHI the
 * Phillies); none for an unknown code, or a league the API does not name.
 */
export function teamNamesFor(names: TeamNames, row: BoardRow, code: string | null): string[] {
  return code === null ? [] : (names[leagueOf(row)]?.[code] ?? []);
}

/** The matchup in full names, for search: "Brooklyn Nets @ Dallas Mavericks". */
export function matchupNames(row: BoardRow, names: TeamNames): string {
  return matchup(row)
    .map((part) => teamNamesFor(names, row, part.text).join(" ") || part.text)
    .join("");
}

/**
 * The expanded row's "why" sentence: a verdict and the two numbers it compares.
 * "Fair chance of the under is 54.08%; Betr needs 54.55% to break even."
 */
export function whySentence(row: BoardRow): { verdict: string; fair: string; need: string } | null {
  const hit = num(row, F.hitPct);
  const breakeven = num(row, F.betrBreakevenPct);
  const edge = edgePts(row);
  if (hit === null || breakeven === null || edge === null) return null;
  return {
    verdict: edge > 0 ? "+EV" : "Not +EV",
    fair: formatPct(hit, 2),
    need: formatPct(breakeven, 2),
  };
}

/** "6.2% vig": a book's hold on its two-way price, in the bettor's word. */
export function vigWords(prices: Prices): string | null {
  const hold = holdPct(prices.over, prices.under);
  return hold === null ? null : `${hold.toFixed(1)}% vig`;
}

export function bookTip(row: BoardRow, { gapLine, prices }: BookLine): string | null {
  return gapLine === null ? vigWords(prices) : `Nearest line to ${num(row, F.line) ?? DASH}`;
}

export function bookNote({ gapLine, prices }: BookLine): string {
  return gapLine === null ? (vigWords(prices) ?? "") : `nearest line ${gapLine}`;
}

function chancesByBook(row: BoardRow): Record<string, number> | undefined {
  return row[F.hitPctByBook] as Record<string, number> | undefined;
}

export function bookChance(row: BoardRow, book: Book, { gapLine }: BookLine): string {
  const chances = chancesByBook(row);
  if (!chances) return "";
  const line = num(row, F.line) ?? DASH;
  const pct = chances[sharpKey(book)];
  if (pct === undefined) return `no estimate at ${line}`;
  return `${gapLine === null ? "" : "est. "}${formatPct(pct)} at ${line}`;
}

const DISAGREE_OVER_POINTS = 10;
const TOO_FEW_BOOKS_SHARE = 1 / 3;

export function hitWarning(row: BoardRow): string | null {
  const chances = Object.values(chancesByBook(row) ?? {});
  if (chances.length === 0) return null;

  const lowest = Math.min(...chances);
  const highest = Math.max(...chances);
  const pointsApart = Number((highest - lowest).toFixed(2));
  if (pointsApart > DISAGREE_OVER_POINTS) {
    return `Sportsbooks disagree: ${formatPct(lowest, 0)} to ${formatPct(highest, 0)}.`;
  }

  const booksWithAPrice = PRICED_BOOKS.filter((book) => bookLine(row, book) !== null).length;
  if (booksWithAPrice <= PRICED_BOOKS.length * TOO_FEW_BOOKS_SHARE) {
    return `Priced by only ${booksWithAPrice} of ${PRICED_BOOKS.length} sportsbooks.`;
  }
  return null;
}

/** One-sided prices make the fair probability an estimate; say so when the row flags it. */
export function oneSidedCaveat(row: BoardRow): string | null {
  return bool(row, F.notTrueDevig) || bool(row, F.undisclosedVigCaveat)
    ? "One-sided price, so this is an estimate."
    : null;
}

const TIME_ZONE = "America/Los_Angeles";

/**
 * `seconds` is for the local board, where back-to-back runs can land in the same minute.
 * `date: false` drops the day for a time minutes away (when an auto-refresh stops).
 */
export function formatPacificTime(
  iso: string,
  { seconds = false, date = true }: { seconds?: boolean; date?: boolean } = {},
): string {
  const text = new Intl.DateTimeFormat("en-US", {
    timeZone: TIME_ZONE,
    ...(date && { month: "short", day: "numeric" }),
    hour: "numeric",
    minute: "2-digit",
    ...(seconds && { second: "2-digit" }),
  }).format(new Date(iso));
  return `${text} PT`;
}
