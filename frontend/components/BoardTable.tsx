"use client";

import {
  type CSSProperties,
  Fragment,
  type ReactNode,
  type RefObject,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { ChipRow } from "@/components/ChipRow";
import { SortArrow, Warning } from "@/components/icons";
import { InfoTip } from "@/components/InfoTip";
import { FiltersPopup } from "@/components/FiltersPopup";
import { isSlashShortcut } from "@/lib/keys";
import { SearchBox } from "@/components/SearchBox";

import {
  BETR,
  type Book,
  type BoardRow,
  DASH,
  F,
  PRICED_BOOKS,
  bool,
  bookChance,
  bookLine,
  bookLogo,
  bookTip,
  edgePts,
  edgeStep,
  formatList,
  formatOdds,
  formatPct,
  fairPriceWords,
  formatSignedPct,
  inAverage,
  linesAround,
  marketWords,
  matchup,
  num,
  pctToAmerican,
  hitHeaderTip,
  hitWarning,
  pickLine,
  pickWords,
  type Prices,
  type Rung,
  rungPrices,
  rowId,
  str,
  type TeamNames,
  whySentence,
} from "@/lib/board";
import {
  activePicks,
  breakdown,
  FACETS,
  type FacetKey,
  filterMenus,
  type Filters,
  type GameState,
  type MenuOption,
  NO_FILTERS,
  NO_PICKS,
  passesFilters,
  pickCount,
} from "@/lib/filters";
import { parseQuery, type SearchEntry, searchEntry, searchHits } from "@/lib/search";

type Prop = { id: string; row: BoardRow; search: SearchEntry };

type SortKey = "player" | "hit";

type Sort = { key: SortKey; dir: 1 | -1 };

type Column = {
  header: ReactNode;
  sortKey: SortKey;
  /** A header tip; the header then shows an ⓘ. */
  tip?: string;
  hint?: string;
  className?: string;
  /** A per-row class on the cell, added to `className` (the Hit % fill step). */
  cellClass?: (row: BoardRow) => string | null;
  cell: (row: BoardRow) => ReactNode;
};

const DEFAULT_SORT: Sort = { key: "hit", dir: -1 };

/**
 * Rows shown at first, and added by each "Show more". Growing one list instead of numbered
 * pages keeps every earlier match on screen; filters and sort still cover the whole board.
 */
const PAGE_SIZE = 50;

/** Hit % sorts on EV: the same order as the edge, which is what the colour shows. */
const SORT_VALUE: Record<SortKey, (row: BoardRow) => string | number | null> = {
  player: (row) => str(row, F.player),
  hit: (row) => num(row, F.evPct),
};

/** Sort a copy; rows missing the value go last in either direction. */
function sorted(props: Prop[], { key, dir }: Sort): Prop[] {
  const value = SORT_VALUE[key];
  return [...props].sort((a, b) => {
    const x = value(a.row);
    const y = value(b.row);
    if (x === null) return y === null ? 0 : 1;
    if (y === null) return -1;
    const order =
      typeof x === "string" && typeof y === "string"
        ? x.localeCompare(y)
        : x < y
          ? -1
          : x > y
            ? 1
            : 0;
    return order * dir;
  });
}

function BookImage({ book }: { book: Book }) {
  return (
    <>
      <img src={bookLogo(book)} alt="" />
      <span className="sr">{book.name}</span>
    </>
  );
}

function Logo({ book }: { book: Book }) {
  return (
    <span className="logo" tabIndex={0} data-tip={book.name} data-tip-named="">
      <BookImage book={book} />
    </span>
  );
}

function PhoneLogo({ book }: { book: Book }) {
  return (
    <span className="phone-logo">
      <BookImage book={book} />
    </span>
  );
}

function PlayerCell({ row }: { row: BoardRow }) {
  const side = str(row, F.side);
  return (
    <>
      <span className="idrow">
        <span className="player">{str(row, F.player) ?? DASH}</span>
        <span className="bar" aria-hidden="true" />
        <span className="matchup">
          {matchup(row).map((part, i) =>
            part.own ? <b key={i}>{part.text}</b> : <Fragment key={i}>{part.text}</Fragment>,
          )}
        </span>
        {bool(row, F.isLive) && <span className="live">LIVE</span>}
      </span>
      <span className="pickrow">
        <span className={`sl ${side ?? ""}`}>{pickLine(row)}</span>
        <span className="mk">{marketWords(str(row, F.market))}</span>
      </span>
    </>
  );
}

function HitCell({ row }: { row: BoardRow }) {
  const hit = num(row, F.hitPct);
  const warning = hitWarning(row);
  const fairOdds = hit === null ? undefined : `Fair odds ${formatOdds(pctToAmerican(hit))}`;
  return (
    <span className="mstack" data-tip={warning ?? fairOdds}>
      <span className="hit">
        {formatPct(hit)}
        {warning && <Warning />}
        {warning && <span className="sr">{warning}</span>}
      </span>
      <span className="evline">{formatSignedPct(num(row, F.evPct))} EV</span>
    </span>
  );
}

/** "+105/-135" with the picked side bold; over always first. A missing side is a muted dash. */
function OddsPair({ prices, side }: { prices: Prices; side: string | null }) {
  const priceText = (price: number | null, picked: boolean) => (
    <span className={picked ? (price === null ? "on none" : "on") : undefined}>
      {formatOdds(price)}
    </span>
  );
  return (
    <>
      {priceText(prices.over, side === "over")}
      <span className="sep">/</span>
      {priceText(prices.under, side === "under")}
    </>
  );
}

function BookCell({ row, book }: { row: BoardRow; book: Book }) {
  const shown = bookLine(row, book);
  if (shown === null) {
    return (
      <>
        <span className="quote-head">
          <PhoneLogo book={book} />
        </span>
        <span className="none">{DASH}</span>
      </>
    );
  }
  const counted = inAverage(row, book);
  return (
    <span className={counted ? "slash" : "slash unused"} data-tip={bookTip(row, shown) ?? undefined}>
      <span className="quote-head">
        <PhoneLogo book={book} />
        {shown.gapLine !== null && <span className="gapline">{shown.gapLine}</span>}
      </span>
      <OddsPair prices={shown.prices} side={counted ? str(row, F.side) : null} />
    </span>
  );
}

function RungPrice({ rung }: { rung: Rung | null }) {
  if (rung === null) return <span />;
  return (
    <span>
      <span className="lead">{rung.line}</span>
      <span>
        <OddsPair prices={rungPrices(rung)} side={null} />
      </span>
    </span>
  );
}

function BookLines({ row, book }: { row: BoardRow; book: Book }) {
  const { below, above } = linesAround(row, book);
  const chance = bookLine(row, book) === null ? DASH : bookChance(row, book);
  return (
    <div className="slots">
      <RungPrice rung={above} />
      <span className={inAverage(row, book) ? "at" : "at unused"}>
        <span className="whole">{chance}</span>
      </span>
      <RungPrice rung={below} />
    </div>
  );
}

export function Detail({ row, books }: { row: BoardRow; books: Book[] }) {
  const why = whySentence(row);
  const warning = hitWarning(row);
  const side = str(row, F.side);
  return (
    <>
      <td className="sticky-col">
        <div>
          <p className="why">
            {why ? (
              <>
                <span className={why.verdict === "+EV" ? "verdict good" : "verdict"}>{why.verdict}</span>
                {pickWords(side)} hits <b>{why.fair}</b> of the time. Betr breaks even at{" "}
                <b>{why.need}</b>.
              </>
            ) : (
              "Not enough prices to call this one."
            )}
          </p>
          <p className="source">{fairPriceWords(row)}</p>
          {warning && <p className="caveat">{warning}</p>}
        </div>
      </td>
      <td className="lines">
        <div className="slots">
          <span className="way" aria-hidden="true">
            ↑
          </span>
          <span className="at">
            <span className="whole betr">
              <BookImage book={BETR} /> {num(row, F.line) ?? DASH}
            </span>
          </span>
          <span className="way" aria-hidden="true">
            ↓
          </span>
        </div>
      </td>
      {books.map((book) => (
        <td className="lines" key={book.key}>
          <PhoneLogo book={book} />
          <BookLines row={row} book={book} />
        </td>
      ))}
    </>
  );
}

function setUnfoldHeight(detail: HTMLTableRowElement | null) {
  detail?.style.setProperty("--h", `${detail.scrollHeight}px`);
}

function shownBooks(rows: BoardRow[]): Book[] {
  return PRICED_BOOKS.filter((book) => rows.some((row) => bookLine(row, book) !== null));
}

function columnsFor(rows: BoardRow[]): Column[] {
  return [
    {
      header: "Player",
      hint: "Tap a row for details",
      sortKey: "player",
      className: "sticky-col",
      cell: (row) => <PlayerCell row={row} />,
    },
    {
      header: "Hit %",
      sortKey: "hit",
      tip: hitHeaderTip(rows),
      className: "metric",
      cellClass: (row) => edgeStep(edgePts(row)),
      cell: (row) => <HitCell row={row} />,
    },
  ];
}

const GAME_STATES: { value: GameState; label: string }[] = [
  { value: "all", label: "All" },
  { value: "pre", label: "Pre-game" },
  { value: "live", label: "Live" },
];

/** The zero-result row's list of what is narrowing the board: "DAL (NBA), +EV only and “kyr”". */
function activeSummary(options: Record<FacetKey, MenuOption[]>, filters: Filters): string {
  const parts = activePicks(options, filters).map((chip) => chip.label);
  if (filters.plusEvOnly) parts.push("+EV only");
  if (filters.gameState !== "all") {
    parts.push(filters.gameState === "live" ? "Live" : "Pre-game");
  }
  if (filters.text.trim()) parts.push(`“${filters.text.trim()}”`);
  return formatList(parts);
}

function FilterBar({
  options,
  filters,
  onChange,
  searchRef,
  filtersButtonRef,
  count,
  shown,
}: {
  options: Record<FacetKey, MenuOption[]>;
  filters: Filters;
  onChange: (change: Partial<Filters>) => void;
  searchRef: RefObject<HTMLInputElement | null>;
  filtersButtonRef: RefObject<HTMLButtonElement | null>;
  count: string;
  shown: number;
}) {
  return (
    <>
      <div className="filters" role="group" aria-label="Filters">
        <button
          type="button"
          className="evt"
          aria-pressed={filters.plusEvOnly}
          onClick={() => onChange({ plusEvOnly: !filters.plusEvOnly })}
        >
          +EV only
        </button>
        <div className="seg" role="group" aria-label="Game state">
          {GAME_STATES.map(({ value, label }) => (
            <button
              key={value}
              type="button"
              aria-pressed={filters.gameState === value}
              onClick={() => onChange({ gameState: value })}
            >
              {label}
            </button>
          ))}
        </div>
        <FiltersPopup
          options={options}
          filters={filters}
          onChange={onChange}
          shown={shown}
          triggerRef={filtersButtonRef}
        />
        <SearchBox text={filters.text} onText={(text) => onChange({ text })} inputRef={searchRef} />
        <span className="count" aria-live="polite">
          {count}
        </span>
      </div>
      <ChipRow
        options={options}
        filters={filters}
        onChange={onChange}
        filtersButtonRef={filtersButtonRef}
      />
    </>
  );
}

function SortHeader({
  col,
  sort,
  onSort,
}: {
  col: Column;
  sort: Sort;
  onSort: (key: SortKey) => void;
}) {
  const active = sort.key === col.sortKey;
  const dir = sort.dir < 0 ? "descending" : "ascending";
  return (
    <th scope="col" className={col.className} aria-sort={active ? dir : undefined}>
      <span className="head">
        <button type="button" className="sort" onClick={() => onSort(col.sortKey)}>
          {col.header}
          <span className="arrow">{active && <SortArrow up={sort.dir > 0} />}</span>
        </button>
        {col.tip && <InfoTip tip={col.tip} label={`About ${col.header}`} />}
        {col.hint && (
          <span className="hint" aria-hidden="true">
            <span className="bar" />
            {col.hint}
          </span>
        )}
      </span>
    </th>
  );
}

export function BoardTable({
  rows,
  teamNames,
  emptyText = "No props on the board.",
}: {
  rows: BoardRow[];
  teamNames: TeamNames;
  emptyText?: string;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const [foldingShut, setFoldingShut] = useState<string | null>(null);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [sort, setSort] = useState<Sort>(DEFAULT_SORT);
  const [shownCount, setShownCount] = useState(PAGE_SIZE);
  /** Position of the first row a "Show more" added, to bring into view once it renders. */
  const [revealFrom, setRevealFrom] = useState<number | null>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const toggledFrom = useRef<{ tableRow: HTMLElement; top: number } | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const filtersButtonRef = useRef<HTMLButtonElement>(null);

  // `/` jumps to search. While the Filters popup is open it owns `/` (its own search box).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!isSlashShortcut(event) || document.querySelector('[aria-modal="true"]')) return;
      event.preventDefault();
      searchRef.current?.focus();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const books = useMemo(() => shownBooks(rows), [rows]);
  const columns = useMemo(() => columnsFor(rows), [rows]);
  const props = useMemo(
    () => rows.map((row): Prop => ({ id: rowId(row), row, search: searchEntry(row, teamNames) })),
    [rows, teamNames],
  );
  const query = useMemo(() => parseQuery(filters.text), [filters.text]);
  const matching = useMemo(
    () =>
      sorted(
        searchHits(
          props.filter(({ row }) => passesFilters(row, filters)),
          ({ search }) => search,
          query,
        ),
        sort,
      ),
    [props, filters, sort, query],
  );
  const { options } = useMemo(
    () => filterMenus(rows, filters, teamNames),
    [rows, filters, teamNames],
  );

  // Scroll the table so the first added row sits one row below the top, keeping the last
  // row already read in sight. Focus stays on the button that was pressed.
  useEffect(() => {
    const grid = gridRef.current;
    if (revealFrom === null || !grid) return;
    setRevealFrom(null);
    const first = grid.querySelector<HTMLElement>(`tr.prop[data-pos="${revealFrom}"]`);
    const head = grid.querySelector("thead");
    if (!first || !head) return;
    const lastRead = first.previousElementSibling as HTMLElement | null;
    const offset =
      first.getBoundingClientRect().top -
      grid.getBoundingClientRect().top -
      head.getBoundingClientRect().height -
      (lastRead?.getBoundingClientRect().height ?? 0);
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    grid.scrollBy({ top: offset, behavior: still ? "auto" : "smooth" });
    // "Show all" and the last "Show more" remove the button that held focus.
    if (!grid.contains(document.activeElement)) first.focus({ preventScroll: true });
  }, [revealFrom]);

  useLayoutEffect(() => {
    const grid = gridRef.current;
    if (!toggledFrom.current || !grid) return;
    const { tableRow, top } = toggledFrom.current;
    toggledFrom.current = null;
    tableRow.style.removeProperty("--moved-up");
    grid.scrollTop += tableRow.getBoundingClientRect().top - top;
    const movedUp = top - tableRow.getBoundingClientRect().top;
    if (movedUp > 1) tableRow.style.setProperty("--moved-up", `${movedUp}px`);
  }, [open]);

  if (!rows.length) {
    return <p className="empty">{emptyText}</p>;
  }

  // Any filter or sort change goes back to the first page, scrolled to its top: left where it
  // was, the shorter table would snap to wherever its new end falls.
  const firstPage = () => {
    setShownCount(PAGE_SIZE);
    gridRef.current?.scrollTo({ top: 0 });
  };
  const changeFilters = (change: Partial<Filters>) => {
    setFilters((current) => ({ ...current, ...change }));
    firstPage();
  };
  // The zero-result row's buttons vanish with it, so focus goes to what each one cleared.
  const clearPicks = () => {
    changeFilters(NO_PICKS);
    filtersButtonRef.current?.focus();
  };
  const clearSearch = () => {
    changeFilters({ text: "" });
    searchRef.current?.focus();
  };
  const picked = pickCount(filters) > 0;
  const typed = filters.text.trim() !== "";
  const changeSort = (key: SortKey) => {
    setSort((current) =>
      current.key === key
        ? { key, dir: current.dir === 1 ? -1 : 1 }
        : { key, dir: key === "player" ? 1 : -1 },
    );
    firstPage();
  };

  const visible = matching.slice(0, shownCount);
  const remaining = matching.length - visible.length;
  const showTo = (count: number) => {
    setRevealFrom(visible.length);
    setShownCount(count);
  };

  return (
    <>
      <FilterBar
        options={options}
        filters={filters}
        onChange={changeFilters}
        searchRef={searchRef}
        filtersButtonRef={filtersButtonRef}
        count={breakdown(matching)}
        shown={matching.length}
      />
      <div className="grid" ref={gridRef}>
        <table className="board" style={{ "--books": books.length } as CSSProperties}>
          <thead>
            <tr>
              {columns.map((col) => (
                <SortHeader
                  key={col.sortKey}
                  col={col}
                  sort={sort}
                  onSort={changeSort}
                />
              ))}
              {books.map((book) => (
                <th key={book.key} scope="col" className="book">
                  <Logo book={book} />
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 && (
              <tr>
                <td colSpan={columns.length + books.length} className="empty">
                  No props match {activeSummary(options, filters)}.{" "}
                  {picked && (
                    <button type="button" className="link" onClick={clearPicks}>
                      Clear filters
                    </button>
                  )}
                  {picked && typed && " · "}
                  {typed && (
                    <button type="button" className="link" onClick={clearSearch}>
                      Clear search
                    </button>
                  )}
                </td>
              </tr>
            )}
            {visible.map(({ id, row }, pos) => {
              const isOpen = open === id;
              const toggle = (tableRow: HTMLElement) => {
                toggledFrom.current = { tableRow, top: tableRow.getBoundingClientRect().top };
                setOpen(isOpen ? null : id);
                setFoldingShut(isOpen ? id : null);
              };
              return (
                <Fragment key={id}>
                  <tr
                    className="prop"
                    data-pos={pos}
                    tabIndex={0}
                    aria-expanded={isOpen}
                    onClick={(event) => {
                      if ((event.target as Element).closest(".logo")) return;
                      toggle(event.currentTarget);
                    }}
                    onKeyDown={(event) => {
                      if (event.target !== event.currentTarget) return;
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        toggle(event.currentTarget);
                      }
                    }}
                  >
                    {columns.map((col) => (
                      <td
                        key={col.sortKey}
                        className={
                          [col.className, col.cellClass?.(row)].filter(Boolean).join(" ") ||
                          undefined
                        }
                      >
                        {col.cell(row)}
                      </td>
                    ))}
                    {books.length > 0 && (
                      <td className="odds" colSpan={books.length}>
                        <div className="odds-row">
                          {books.map((book) => (
                            <div className="book" key={book.key}>
                              <BookCell row={row} book={book} />
                            </div>
                          ))}
                        </div>
                      </td>
                    )}
                  </tr>
                  {(isOpen || foldingShut === id) && (
                    <tr
                      className={isOpen ? "detail" : "detail closing"}
                      ref={setUnfoldHeight}
                      onAnimationEnd={(event) => {
                        if (!isOpen && event.target === event.currentTarget) setFoldingShut(null);
                      }}
                    >
                      <Detail row={row} books={books} />
                    </tr>
                  )}
                </Fragment>
              );
            })}
            {matching.length > PAGE_SIZE && (
              <tr className="more-row">
                <td colSpan={columns.length + books.length}>
                  <div className="more-inner">
                    <span className="progress" aria-live="polite">
                      {remaining > 0
                        ? `Showing ${visible.length} of ${matching.length}`
                        : `Showing all ${matching.length}`}
                    </span>
                    {remaining > 0 && (
                      <>
                        <button
                          type="button"
                          className="more"
                          onClick={() => showTo(shownCount + PAGE_SIZE)}
                        >
                          Show {Math.min(PAGE_SIZE, remaining)} more
                        </button>
                        <button
                          type="button"
                          className="link"
                          onClick={() => showTo(matching.length)}
                        >
                          Show all
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
