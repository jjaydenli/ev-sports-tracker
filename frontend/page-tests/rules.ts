import { type Control, type Kind, PHONE_SIDEWAYS, type Snapshot } from "./board-page";

const RETURNS_TABLE_TO_TOP: Kind[] = [
  "+EV only",
  "game state",
  "search",
  "search ×",
  "chip ×",
  "chips' Clear all",
  "sort",
  "empty table's clear link",
  "category ×",
  "Show/Hide",
  "All row",
  "option",
  "popup's clear search link",
  "popup's Clear all",
];
const SCROLLS_TABLE: Kind[] = ["row", "Show more", "Show all"];
const CENTRED: Kind[] = ["Show more", "Show all", "empty table's clear link"];
const CHANGES_MANY_OPTIONS: Kind[] = [
  "category",
  "category ×",
  "Show/Hide",
  "All row",
  "chip ×",
  "chips' Clear all",
  "popup's Clear all",
];
const TYPED_INTO: Kind[] = ["search", "popup search"];
const CHIP_ROW_GAP = 8;
const IN_CHIP_ROW: Kind[] = ["chip ×", "chips' Clear all"];

export type Visit = { lastOpenedRow: string | null; firstLooks: Map<string, string> };

const id = (control: Control) => `${control.kind} "${control.name}"`;
const moved = (from: number, to: number) => Math.abs(to - from) > 1;

const controlsById = ({ controls }: Snapshot) => new Map(controls.map((control) => [id(control), control]));

const scrollOnceShorter = (before: Snapshot, after: Snapshot) =>
  Math.min(before.pageScroll, after.maxPageScroll);

function scrolling(before: Snapshot, after: Snapshot, tapped: Control): string[] {
  const broken = [];
  const typingMadeItShorter =
    TYPED_INTO.includes(tapped.kind) && after.pageScroll < before.pageScroll;
  const tappedNow = after.controls.find((control) => id(control) === id(tapped));
  const heldInPlace = tappedNow && !moved(tapped.top, tappedNow.top);
  const pageShift = Math.abs(after.pageScroll - scrollOnceShorter(before, after));
  const chipRowMadeRoom =
    before.chipRowHeight !== after.chipRowHeight &&
    pageShift <= Math.max(before.chipRowHeight, after.chipRowHeight) + CHIP_ROW_GAP + 1;
  if (pageShift > 1 && !typingMadeItShorter && !heldInPlace && !chipRowMadeRoom) {
    broken.push(`the page scrolled from ${before.pageScroll} to ${after.pageScroll}`);
  }
  const wentToTop = after.tableScroll === 0 && RETURNS_TABLE_TO_TOP.includes(tapped.kind);
  if (
    moved(before.tableScroll, after.tableScroll) &&
    !wentToTop &&
    !SCROLLS_TABLE.includes(tapped.kind)
  ) {
    broken.push(`the table scrolled from ${before.tableScroll} to ${after.tableScroll}`);
  }
  if (after.extraPageWidth > 1) {
    broken.push(`the page is ${after.extraPageWidth} px wider than the screen`);
  }
  return broken;
}

function movement(before: Snapshot, after: Snapshot, tapped: Control): string[] {
  if (before.popupOpen !== after.popupOpen) return [];
  const broken = [];
  const samePlace = !moved(before.pageScroll, after.pageScroll);
  const chipRowChanged = before.chipRowHeight !== after.chipRowHeight;
  const was = controlsById(before);
  for (const control of after.controls) {
    const old = was.get(id(control));
    const mayMove = control.kind === "row" || [...CENTRED, ...IN_CHIP_ROW].includes(control.kind);
    if (!old || mayMove) continue;
    if (moved(old.left, control.left)) {
      broken.push(`${id(control)} moved sideways from ${old.left} to ${control.left}`);
    }
    const mayMoveDown = tapped.kind === "category" || (chipRowChanged && control.inTable);
    const wasAbove = samePlace && old.top <= tapped.top;
    if (wasAbove && !mayMoveDown && moved(old.top, control.top)) {
      broken.push(`${id(control)}, above the tap, moved from ${old.top} to ${control.top}`);
    }
  }
  return broken;
}

function openRow(
  before: Snapshot,
  after: Snapshot,
  tapped: Control,
  lastOpenedRow: string | null,
): string[] {
  const broken = [];
  const onBoard = after.controls.some(({ kind, name }) => kind === "row" && name === lastOpenedRow);
  const expected = onBoard ? lastOpenedRow : null;
  if (after.openRow !== expected) {
    broken.push(`the open row is ${after.openRow}, not ${expected}`);
  }
  const pushedDown = before.pageScroll - scrollOnceShorter(before, after);
  const expectedTop = tapped.top + pushedDown;
  if (tapped.kind === "row" && after.openRow && moved(expectedTop, after.openRowTop)) {
    broken.push(`the tapped row moved from ${expectedTop} to ${after.openRowTop}`);
  }
  if (after.detailRows !== (after.openRow ? 1 : 0)) {
    broken.push(`${after.detailRows} opened details for open row ${after.openRow}`);
  }
  return broken;
}

function options(before: Snapshot, after: Snapshot, tapped: Control): string[] {
  if (CHANGES_MANY_OPTIONS.includes(tapped.kind)) return [];
  const broken = [];
  const was = controlsById(before);
  for (const control of after.controls) {
    const old = was.get(id(control));
    if (!old || control.kind !== "option") continue;
    const isTapped = id(control) === id(tapped);
    if (isTapped && old.state === control.state) broken.push(`${id(control)} did not change`);
    if (!isTapped && old.state !== control.state) broken.push(`${id(control)} changed too`);
  }
  return broken;
}

function firstDifference(oldLook: string, newLook: string): string {
  const newStyles = newLook.split("\n");
  const oldStyles = oldLook.split("\n");
  const at = oldStyles.findIndex((style, index) => style !== newStyles[index]);
  return `${oldStyles[at]} became ${newStyles[at]}`;
}

function looksOnTouchScreen(before: Snapshot, after: Snapshot, { firstLooks }: Visit): string[] {
  if (!after.touchScreen) return [];
  const inState = (control: Control) => `${id(control)} ${control.styledAs}`;
  for (const control of [...before.controls, ...after.controls]) {
    const known = firstLooks.has(inState(control));
    if (!known && !control.hovered) firstLooks.set(inState(control), control.look);
  }
  const broken = [];
  for (const control of after.controls) {
    const firstLook = firstLooks.get(inState(control));
    if (!firstLook || firstLook === control.look) continue;
    const problem = control.hovered ? "keeps its hover style after a tap" : "looks different in the same state";
    broken.push(`${id(control)} ${problem}: ${firstDifference(firstLook, control.look)}`);
  }
  return broken;
}

function cutOff(after: Snapshot): string[] {
  return after.controls
    .filter((control) => !control.inSideScroller)
    .filter((control) => control.left < -1 || control.right > after.screenWidth + 1)
    .map((control) => `${id(control)} is cut off by the screen's edge`);
}

const chipCount = ({ controls }: Snapshot) => controls.filter(({ kind }) => kind === "chip ×").length;
const picksChanged = (before: Snapshot, after: Snapshot) => chipCount(before) !== chipCount(after);

export const KNOWN_BUGS = {
  "a tapped control keeps its hover style on a phone": (broken) =>
    /keeps its hover style after a tap/.test(broken),
  "in Chrome, a table that grows scrolls a page that was at its end": (broken, before, _tapped, after) =>
    /^the page scrolled/.test(broken) &&
    before.pageScroll >= before.maxPageScroll - 1 &&
    after.pageScroll > before.pageScroll,
  "a first pick moves the search box": (broken, before, _tapped, after) =>
    picksChanged(before, after) && /^search( ×)? .* moved/.test(broken),
  "a pick pushes the phone's category tabs sideways": (broken, before, _tapped, after) =>
    before.screenWidth <= 720 && picksChanged(before, after) && /^category .* moved sideways/.test(broken),
  "the popup runs off a phone held sideways": (broken, before, _tapped, after) =>
    before.screenWidth === PHONE_SIDEWAYS.viewport.width &&
    (before.popupOpen || after.popupOpen) &&
    /wider than the screen|cut off by|moved sideways|^the page scrolled/.test(broken),
  "closing the popup scrolls the page to a half-hidden Filters button": (broken, before, tapped) =>
    before.popupOpen &&
    ["popup ×", "popup's Show props"].includes(tapped.kind) &&
    /^the page scrolled/.test(broken),
  "sorting with a row open replays its opening, which can scroll the page": (broken, before, tapped) =>
    tapped.kind === "sort" && before.openRow !== null && /^the page scrolled/.test(broken),
  "an opened row out of sight adds blank space under the board": (broken, before, _tapped, after) =>
    before.blankSpaceFromOpenRow + after.blankSpaceFromOpenRow > 0 && /^the (page scrolled|tapped row moved)/.test(broken),
  "in Safari, opening the row above an open last row pushes it down": (broken, before, tapped) =>
    /^the tapped row moved/.test(broken) &&
    before.openRowTop > tapped.top &&
    before.tableScroll >= before.maxTableScroll - 1,
  "opening a row below an open one pulls it up": (broken, before, tapped) =>
    /^the tapped row moved/.test(broken) &&
    before.openRowTop < tapped.top &&
    before.tableScroll < before.detailHeight,
} satisfies Record<
  string,
  (broken: string, before: Snapshot, tapped: Control, after: Snapshot) => boolean
>;

export function newlyBrokenRules(
  before: Snapshot,
  after: Snapshot,
  tapped: Control,
  visit: Visit,
): string[] {
  const broken = [
    ...scrolling(before, after, tapped),
    ...movement(before, after, tapped),
    ...openRow(before, after, tapped, visit.lastOpenedRow),
    ...options(before, after, tapped),
    ...looksOnTouchScreen(before, after, visit),
    ...cutOff(after),
    ...after.unlisted.map((html) => `a control missing from CONTROLS: ${html}`),
  ];
  return broken.filter(
    (rule) => !Object.values(KNOWN_BUGS).some((isKnown) => isKnown(rule, before, tapped, after)),
  );
}
