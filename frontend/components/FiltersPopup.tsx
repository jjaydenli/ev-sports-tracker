"use client";

import {
  Fragment,
  type KeyboardEvent,
  type RefObject,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";

import { Chevron, Magnifier, Sliders, Tick } from "@/components/icons";
import {
  ALL,
  allLabel,
  allState,
  available,
  FACET_KEYS,
  flip,
  FACETS,
  type FacetKey,
  leagueLogo,
  leagueTiles,
  type Filters,
  type MenuOption,
  NO_PICKS,
  pickCount,
  picked,
  plural,
  popupMatches,
  tick,
  unscoped,
} from "@/lib/filters";
import { isSlashShortcut } from "@/lib/keys";

const FOCUSABLE = 'button:not([disabled]):not([tabindex="-1"]), input:not([disabled])';

/**
 * The Filters button and its popup: one home for leagues, games, teams and markets. A category
 * list on the left (tabs on a phone), the picked category's choices on the right, each with its
 * count under the other filters (the search text aside). Picks apply live; OR within a
 * category, AND across them.
 * On a board with two or more leagues the lists group under a foldable heading per league.
 */
export function FiltersPopup({
  options,
  filters,
  onChange,
  shown,
  triggerRef,
}: {
  options: Record<FacetKey, MenuOption[]>;
  filters: Filters;
  onChange: (change: Partial<Filters>) => void;
  /** Rows left with everything applied, the search text included. */
  shown: number;
  /** The Filters button; the chip row hands focus back to it. */
  triggerRef: RefObject<HTMLButtonElement | null>;
}) {
  const [open, setOpen] = useState(false);
  const [cat, setCat] = useState<FacetKey>("league");
  const [query, setQuery] = useState("");
  /** Folded leagues per category; absent until the category is first looked at. */
  const [foldState, setFoldState] = useState<Partial<Record<FacetKey, ReadonlySet<string>>>>({});
  const wrapRef = useRef<HTMLDivElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const popId = useId();

  const facet = FACETS[cat];
  const pick = filters[cat];
  const total = pickCount(filters);
  const mixed = allState(pick) === "mixed";
  const text = filters.text.trim();

  /** Set while the popup plays its way out; it unmounts when that ends. */
  const [closing, setClosing] = useState(false);
  /** The league just unfolded, whose rows fade in; any other mount of a row stays still. */
  const [unfolded, setUnfolded] = useState<string | null>(null);

  const close = (refocus: boolean) => {
    if (refocus) triggerRef.current?.focus();
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) setOpen(false);
    else setClosing(true);
  };
  const closed = () => {
    setOpen(false);
    setClosing(false);
  };

  const focusList = () =>
    (searchRef.current ?? listRef.current?.querySelector<HTMLElement>(".opt"))?.focus();

  useEffect(() => {
    if (!open) return;
    focusList();
    const onDown = (event: MouseEvent) => {
      if (!wrapRef.current?.contains(event.target as Node)) close(false);
    };
    // `/` jumps to this category's search; Leagues has none, so it does nothing there.
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (!isSlashShortcut(event)) return;
      event.preventDefault();
      searchRef.current?.focus();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
    // Focus moves once per open, not on every category switch.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const openOrClose = () => {
    if (open && !closing) return close(false);
    if (!open) setQuery("");
    setClosing(false);
    setUnfolded(null);
    setOpen(true);
  };

  const pickCategory = (key: FacetKey) => {
    setCat(key);
    setQuery("");
    setUnfolded(null);
  };

  const toggle = (o: MenuOption) => {
    const next = tick(pick, o.value);
    // Unpicked with nothing left, the row leaves the list under the focus: move focus first.
    if (!available(o, next)) focusList();
    onChange({ [cat]: next });
  };

  const needle = query.trim().toLowerCase();
  // Only what still has props under the other picks (plus what is picked), narrowed by the search.
  const fits = options[cat].filter((o) => available(o, pick));
  const list = needle ? fits.filter((o) => popupMatches(o, needle)) : fits;
  // Search words that only match what the other picks have filtered out.
  const hiddenHit = needle && !list.length && options[cat].some((o) => popupMatches(o, needle));
  const sectionLeagues = [...new Set(list.map((o) => o.league))];
  // One league or several, the list reads the same: a heading per league over its rows.
  const one = sectionLeagues.length === 1;
  const folded =
    foldState[cat] ??
    new Set(
      sectionLeagues.filter(
        (lg) => !one && !options[cat].some((o) => o.league === lg && picked(pick, o.value)),
      ),
    );
  const toggleFold = (lg: string) => {
    const next = new Set(folded);
    if (!next.delete(lg)) next.add(lg);
    setUnfolded(next.has(lg) ? null : lg);
    setFoldState((state) => ({ ...state, [cat]: next }));
  };

  // Arrow keys step through the list's rows and league headings; Enter and Space toggle.
  const onListKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const items = [
      ...(listRef.current?.querySelectorAll<HTMLElement>(".opt:not(:disabled), .lhead") ?? []),
    ];
    const at = items.indexOf(document.activeElement as HTMLElement);
    const step = event.key === "ArrowDown" ? 1 : -1;
    // Up from the first row goes back to the search box, where ArrowDown came from.
    if (at + step < 0 && searchRef.current) return searchRef.current.focus();
    items[Math.max(0, Math.min(items.length - 1, at + step))]?.focus();
  };

  // Esc closes; Tab stays inside the popup.
  const onDialogKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      return close(true);
    }
    if (event.key !== "Tab") return;
    const items = [...(dialogRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? [])];
    if (!items.length) return;
    const first = items[0];
    const last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  // One result left: Enter picks it. Marked on the row so the key's target is visible.
  const only = needle && list.length === 1 ? list[0] : null;

  // A league as a tile: a circle over its name and count. A league with no props is greyed in
  // place, never hidden; a picked one stays clickable at 0 so the pick can be undone.
  const tile = (o: MenuOption) => {
    const on = picked(pick, o.value);
    const empty = !o.count && !on;
    const logo = leagueLogo(o.value);
    return (
      <button
        key={o.value}
        type="button"
        className="opt ltile"
        role="checkbox"
        aria-checked={on}
        disabled={empty}
        onClick={() => toggle(o)}
      >
        <span className="disc" aria-hidden="true">
          {logo ? <img src={logo} alt="" width={48} height={48} /> : o.name}
        </span>
        <span className="nm">
          <span className="nt">{o.name}</span>
        </span>
        <span className="n">{o.count ? plural(o.count, "prop") : "No props"}</span>
      </button>
    );
  };

  const row = (o: MenuOption) => {
    const code = cat === "team" ? unscoped(o.value) : null;
    return (
      <button
        key={o.value}
        type="button"
        className={`opt${o === only ? " armed" : ""}${o.league === unfolded ? " unfold" : ""}`}
        role="checkbox"
        aria-checked={picked(pick, o.value)}
        onClick={() => toggle(o)}
      >
        <span className="nm">
          <span className="nt">{code ?? o.name}</span>
          {code && code !== o.name && <span className="code">{o.name}</span>}
          {o.live && <span className="live">LIVE</span>}
        </span>
        {/* The key rides inside the count cell: the row is a fixed grid, a fifth item would wrap. */}
        <span className="n">
          {o === only && (
            <kbd className="skey" aria-hidden="true">
              ↵
            </kbd>
          )}
          {o.count}
        </span>
        <Tick hide={pick.except} />
      </button>
    );
  };

  return (
    <div className="dd" ref={wrapRef}>
      <button
        ref={triggerRef}
        type="button"
        className="trig"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? popId : undefined}
        onClick={openOrClose}
      >
        <Sliders />
        Filters
        {total > 0 && <sup className="tn">({total})</sup>}
      </button>
      {open && (
        <>
          <div className={closing ? "scrim closing" : "scrim"} onClick={() => close(true)} />
          <div
            className={closing ? "fpop closing" : "fpop"}
            onAnimationEnd={(event) => {
              if (closing && event.target === event.currentTarget) closed();
            }}
            id={popId}
            role="dialog"
            aria-modal="true"
            aria-label="Filters"
            ref={dialogRef}
            onKeyDown={onDialogKey}
          >
            <div className="phead">
              <h3>Filters</h3>
              <button type="button" className="xbtn" aria-label="Close" onClick={() => close(true)}>
                ×
              </button>
            </div>
            <div className="fbody">
              <div className="fcats" role="group" aria-label="Category">
                {FACET_KEYS.map((key) => {
                  const { title } = FACETS[key];
                  const n = filters[key].set.size;
                  // The × is a sibling of the tab button, never inside it: a button can't hold one.
                  return (
                    <div key={key} className="fcatw">
                      <button
                        type="button"
                        className="fcat"
                        aria-pressed={key === cat}
                        onClick={() => pickCategory(key)}
                      >
                        {/* data-label holds the bold copy that reserves the pressed width. */}
                        <span className="fl" data-label={title}>
                          {title}
                        </span>
                        {n > 0 && <span className="fn">{n}</span>}
                      </button>
                      {n > 0 && (
                        <button
                          type="button"
                          className="fx"
                          aria-label={`Clear ${title}`}
                          onClick={(event) => {
                            // The × leaves with the picks; focus moves to its tab.
                            (event.currentTarget.previousElementSibling as HTMLElement).focus();
                            onChange({ [key]: ALL });
                          }}
                        >
                          ×
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
              <div className="fpanel">
                {facet.search && (
                  <div className="lsearch">
                    <Magnifier />
                    <input
                      ref={searchRef}
                      type="search"
                      placeholder={facet.search}
                      aria-label={facet.search}
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === "ArrowDown") {
                          event.preventDefault();
                          listRef.current?.querySelector<HTMLElement>(".opt, .lhead")?.focus();
                        } else if (event.key === "Escape") {
                          // First Esc leaves the search (text kept); the next one closes.
                          event.preventDefault();
                          event.stopPropagation();
                          dialogRef.current
                            ?.querySelector<HTMLElement>('.fcat[aria-pressed="true"]')
                            ?.focus();
                        } else if (event.key === "Enter" && only) {
                          event.preventDefault();
                          toggle(only);
                        }
                      }}
                    />
                    {!query && (
                      <kbd className="skey" aria-hidden="true">
                        /
                      </kbd>
                    )}
                    {query && (
                      <button
                        type="button"
                        className="sclear"
                        aria-label="Clear search"
                        onClick={() => {
                          setQuery("");
                          searchRef.current?.focus();
                        }}
                      >
                        ×
                      </button>
                    )}
                  </div>
                )}
                {/* Always laid out, disabled on All, so a first pick moves nothing. */}
                <div className="fmode" role="group" aria-label="Picked rows">
                  {[false, true].map((except) => (
                    <button
                      key={String(except)}
                      type="button"
                      aria-pressed={pick.except === except}
                      disabled={!pick.set.size}
                      onClick={() => pick.except !== except && onChange({ [cat]: flip(pick) })}
                    >
                      {except ? "Hide" : "Show"}
                    </button>
                  ))}
                </div>
                <div className={pick.except ? "opts hide" : "opts"} ref={listRef} role="group" aria-label={facet.title} onKeyDown={onListKey}>
                  {!needle && !facet.tiles && (
                    <button
                      type="button"
                      className="opt allrow"
                      role="checkbox"
                      aria-checked={mixed ? "mixed" : true}
                      onClick={() => onChange({ [cat]: ALL })}
                    >
                      <span className="nm">{allLabel(cat, filters)}</span>
                      <Tick mixed={mixed} />
                    </button>
                  )}
                  {facet.tiles
                    ? <div className="ltiles">{leagueTiles(options[cat]).map(tile)}</div>
                    : sectionLeagues.map((lg) => {
                        const mine = list.filter((o) => o.league === lg);
                        const shut = !needle && folded.has(lg);
                        const minePicked = mine.filter((o) => picked(pick, o.value));
                        const props = minePicked.reduce((n, o) => n + o.count, 0);
                        return (
                          <Fragment key={lg}>
                            <button
                              type="button"
                              className="lhead"
                              aria-expanded={!shut}
                              onClick={() => toggleFold(lg)}
                            >
                              <Chevron className="fold" />
                              <span>{lg}</span>
                              {/* Beside the name, not in the right column: that column counts props. */}
                              <span className="lsum">{mine.length}</span>
                              {minePicked.length > 0 && (
                                <span className="lpick">
                                  {pick.except && "Hiding "}
                                  {plural(minePicked.length, facet.one)} · {plural(props, "prop")}
                                </span>
                              )}
                            </button>
                            {!shut && mine.map(row)}
                          </Fragment>
                        );
                      })}
                  {!list.length && !facet.tiles && (
                    <p className="nomatch">
                      {!needle
                        ? "Nothing left under your other filters."
                        : hiddenHit
                          ? `No ${facet.one} matches “${query.trim()}” under your other filters.`
                          : `No ${facet.one} matches “${query.trim()}”.`}
                    </p>
                  )}
                </div>
              </div>
            </div>
            {text && (
              <p className="ftext">
                Search “{text}” also applies ·{" "}
                <button
                  type="button"
                  className="link"
                  onClick={() => {
                    // The line goes with the text; focus moves to the list.
                    onChange({ text: "" });
                    focusList();
                  }}
                >
                  Clear
                </button>
              </p>
            )}
            <div className="ffoot">
              <button
                type="button"
                className={total ? "link" : "link idle"}
                aria-hidden={!total}
                tabIndex={total ? undefined : -1}
                onClick={() => {
                  // The button hides once nothing is picked; focus moves to the list.
                  onChange(NO_PICKS);
                  focusList();
                }}
              >
                Clear all
              </button>
              <button type="button" className="more" onClick={() => close(true)}>
                Show {plural(shown, "prop")}
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
