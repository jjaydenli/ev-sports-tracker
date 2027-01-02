import { expect, type Locator, type Page } from "@playwright/test";

export const PHONE = { viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true };
export const PHONE_SIDEWAYS = {
  viewport: { width: 750, height: 348 },
  hasTouch: true,
  isMobile: false,
};
export const DESKTOP = { viewport: { width: 1440, height: 600 }, hasTouch: false, isMobile: false };

export const CONTROLS = {
  "+EV only": ".evt",
  "game state": ".seg button",
  "Filters button": ".trig",
  search: ".sbox input",
  "search ×": ".sbox .sclear",
  "chip ×": ".chip button",
  "chips' Clear all": ".chips > .link",
  sort: ".sort",
  "info icon": ".info-btn",
  row: "tr.prop",
  "Show more": ".more-row .more",
  "Show all": ".more-row .link",
  "empty table's clear link": "td.empty .link",
  "popup ×": ".xbtn",
  category: ".fcat",
  "category ×": ".fx",
  "popup search": ".lsearch input",
  "popup search ×": ".lsearch .sclear",
  "Show/Hide": ".fmode button",
  "All row": ".allrow",
  option: ".opt:not(.allrow)",
  "league heading": ".lhead",
  "popup's clear search link": ".ftext .link",
  "popup's Clear all": ".ffoot .link",
  "popup's Show props": ".ffoot .more",
  "GitHub link": ".source-link",
} as const;

export const POPUP = ".fpop";

export type Kind = keyof typeof CONTROLS;

export type Control = {
  kind: Kind;
  name: string;
  state: string;
  styledAs: string;
  look: string;
  hovered: boolean;
  left: number;
  top: number;
  right: number;
  tapX: number;
  tapY: number;
  reachable: boolean;
  inTable: boolean;
  inSideScroller: boolean;
};

export type Snapshot = {
  controls: Control[];
  unlisted: string[];
  pageScroll: number;
  maxPageScroll: number;
  tableScroll: number;
  maxTableScroll: number;
  chipRowHeight: number;
  extraPageWidth: number;
  blankSpaceFromOpenRow: number;
  screenWidth: number;
  touchScreen: boolean;
  popupOpen: boolean;
  openRow: string | null;
  openRowTop: number;
  detailHeight: number;
  detailRows: number;
};

export function readPage(page: Page): Promise<Snapshot> {
  return page.evaluate((kinds) => {
    const isVisible = (element: Element) => {
      const box = element.getBoundingClientRect();
      const hidden = getComputedStyle(element).visibility === "hidden";
      return box.width > 0 && box.height > 0 && !hidden && !element.closest("[aria-hidden=true]");
    };
    const nameOf = (element: Element) => {
      const text = (selector: string) => element.querySelector(selector)?.textContent;
      if (element.matches("tr.prop")) return `${text(".player")} ${text(".pickrow")}`;
      if (element.matches(".opts > .opt:not(.allrow)")) {
        let heading = element.previousElementSibling;
        while (heading && !heading.matches(".lhead")) heading = heading.previousElementSibling;
        return `${heading?.querySelector("span")?.textContent} ${text(".nt")}`;
      }
      return element.getAttribute("aria-label") ?? text(".nt, .fl") ?? element.textContent ?? "";
    };
    const stateOf = (element: Element) =>
      ["aria-pressed", "aria-checked", "aria-expanded"]
        .map((attribute) => element.getAttribute(attribute))
        .join();
    const partsOf = (element: Element) => [element, ...element.querySelectorAll("*")];
    const styledAs = (element: Element) =>
      [
        stateOf(element),
        element.matches(":disabled"),
        element.matches(":focus"),
        element.matches(":focus-visible"),
        element.matches("tr:first-child"),
        element.closest(".opts")?.className,
        ...partsOf(element).map((part) => `${part.tagName}.${part.getAttribute("class")}`),
      ].join();
    const lookOf = (element: Element) =>
      partsOf(element)
        .flatMap((part) => [undefined, "::before", "::after"].map((pseudo) => getComputedStyle(part, pseudo)))
        .map((style) =>
          [
            `color ${style.color}`,
            `background ${style.backgroundColor}`,
            `border ${parseFloat(style.borderWidth) > 0 ? style.borderColor : "none"}`,
            `shadow ${style.boxShadow}`,
            `outline ${style.outlineStyle}`,
            `opacity ${style.opacity}`,
            `transform ${style.transform}`,
          ].join("\n"),
        )
        .join("\n");

    for (const running of document.getAnimations()) {
      if (running instanceof CSSTransition) running.finish();
    }
    const table = document.querySelector(".grid") as HTMLElement;
    const tableScrollsSideways = getComputedStyle(table).overflowX !== "hidden";
    const pageScrollsSideways = document.documentElement.scrollWidth > window.innerWidth + 1;
    const scrollbarTop = window.innerHeight - (pageScrollsSideways ? 15 : 0);
    const seen = new Map<string, number>();
    const controls: Control[] = [];
    const unlisted: string[] = [];
    for (const element of document.querySelectorAll("button, a[href], input, tr.prop")) {
      if (!isVisible(element)) continue;
      const kind = (Object.keys(kinds) as Kind[]).find((key) => element.matches(kinds[key]));
      if (!kind) {
        unlisted.push(element.outerHTML.slice(0, 120));
        continue;
      }
      const baseName = nameOf(element).trim();
      const count = (seen.get(kind + baseName) ?? 0) + 1;
      seen.set(kind + baseName, count);
      const box = element.getBoundingClientRect();
      const target = (element.querySelector(".disc") ?? element).getBoundingClientRect();
      const tapX = Math.round(target.x + Math.min(target.width / 2, 60));
      const tapY = Math.round(target.y + target.height / 2);
      const onTop = document.elementFromPoint(tapX, tapY);
      controls.push({
        kind,
        name: count > 1 ? `${baseName} (${count})` : baseName,
        state: stateOf(element),
        styledAs: styledAs(element),
        look: lookOf(element),
        hovered: element.matches(":hover"),
        left: box.left,
        top: box.top,
        right: box.right,
        tapX,
        tapY,
        reachable:
          !element.matches(":disabled") &&
          !!onTop &&
          element.contains(onTop) &&
          tapY < scrollbarTop,
        inTable: table.contains(element),
        inSideScroller:
          !!element.closest(".fcats") || (table.contains(element) && tableScrollsSideways),
      });
    }

    const root = document.documentElement;
    const bottomOf = (selector: string) =>
      document.querySelector(selector)?.getBoundingClientRect().bottom ?? 0;
    const openRow = document.querySelector("tr.prop[aria-expanded=true]");
    const details = document.querySelectorAll("tr.detail");
    return {
      controls,
      unlisted,
      pageScroll: window.scrollY,
      maxPageScroll: root.scrollHeight - window.innerHeight,
      tableScroll: table.scrollTop,
      maxTableScroll: table.scrollHeight - table.clientHeight,
      chipRowHeight: document.querySelector(".chips")?.getBoundingClientRect().height ?? 0,
      extraPageWidth: root.scrollWidth - window.innerWidth,
      blankSpaceFromOpenRow: Math.max(0, bottomOf("tr.detail .sr") - bottomOf("main")),
      screenWidth: window.innerWidth,
      touchScreen: matchMedia("(pointer: coarse)").matches,
      popupOpen: !!document.querySelector(".fpop"),
      openRow: openRow && nameOf(openRow).trim(),
      openRowTop: openRow?.getBoundingClientRect().top ?? 0,
      detailHeight: details[0]?.getBoundingClientRect().height ?? 0,
      detailRows: details.length,
    };
  }, CONTROLS);
}

export async function skipToSettledPage(page: Page): Promise<void> {
  await page.evaluate(async () => {
    const finishAnimations = () => {
      const running = document
        .getAnimations()
        .filter((animation) => Number.isFinite(animation.effect?.getComputedTiming().endTime))
        .filter((animation) => animation.playState === "running");
      for (const animation of running) animation.finish();
      return running.length;
    };
    const scrollPositions = () =>
      [window.scrollY, ...[...document.querySelectorAll(".grid, .opts")].map((e) => e.scrollTop)].join();
    const deadline = performance.now() + 3000;
    let stillFrames = 0;
    let last = scrollPositions();
    while (stillFrames < 2 && performance.now() < deadline) {
      await new Promise(requestAnimationFrame);
      const finished = finishAnimations();
      const now = scrollPositions();
      stillFrames = finished === 0 && now === last ? stillFrames + 1 : 0;
      last = now;
    }
  });
}

export async function scrollToEnd(page: Page): Promise<void> {
  await page.evaluate(() => {
    document.querySelector(".grid")?.scrollBy(0, 100_000);
    window.scrollTo(0, 100_000);
  });
}

export async function openBoardAndWaitForReact(page: Page): Promise<void> {
  await page.goto("/");
  const popup = page.locator(POPUP);
  const button = page.locator(CONTROLS["Filters button"]);
  await expect(async () => {
    await tapOn(page, button);
    await expect(popup).toBeVisible({ timeout: 250 });
  }).toPass();
  await skipToSettledPage(page);
  const showProps = page.locator(CONTROLS["popup's Show props"]);
  await showProps.scrollIntoViewIfNeeded();
  await tapOn(page, showProps);
  await expect(popup).toHaveCount(0);
  await page.evaluate(() => window.scrollTo(0, 0));
  await skipToSettledPage(page);
}

export async function tapWithoutScrolling(page: Page, x: number, y: number): Promise<void> {
  const touch = await page.evaluate(() => matchMedia("(pointer: coarse)").matches);
  const clicked = page.evaluate(
    () =>
      new Promise<void>((resolve) => {
        window.addEventListener("click", () => resolve(), { capture: true, once: true });
        setTimeout(resolve, 1000);
      }),
  );
  if (touch) await page.touchscreen.tap(x, y);
  else await page.mouse.click(x, y);
  await clicked;
}

export async function tapOn(page: Page, target: Locator): Promise<void> {
  const box = await target.boundingBox();
  if (!box) throw new Error(`nothing to tap: ${target}`);
  await tapWithoutScrolling(page, box.x + Math.min(box.width / 2, 60), box.y + box.height / 2);
}

export async function topOf(target: Locator): Promise<number> {
  return target.evaluate((element) => element.getBoundingClientRect().top);
}

export async function dragInChrome(
  page: Page,
  from: { x: number; y: number },
  to: { x: number; y: number },
): Promise<void> {
  const input = await page.context().newCDPSession(page);
  const STEPS = 12;
  await input.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [from] });
  for (let step = 1; step <= STEPS; step++) {
    const x = from.x + ((to.x - from.x) * step) / STEPS;
    const y = from.y + ((to.y - from.y) * step) / STEPS;
    await input.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y }] });
    await page.evaluate(() => new Promise(requestAnimationFrame));
  }
  await input.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
}

export async function centreOf(target: Locator): Promise<{ x: number; y: number }> {
  const box = await target.boundingBox();
  if (!box) throw new Error(`not on screen: ${target}`);
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}
