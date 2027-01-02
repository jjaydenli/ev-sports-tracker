import { expect, test } from "@playwright/test";

import {
  centreOf,
  CONTROLS,
  DESKTOP,
  dragInChrome,
  openBoardAndWaitForReact,
  PHONE,
  PHONE_SIDEWAYS,
  POPUP,
  scrollToEnd,
  skipToSettledPage,
  tapOn,
  topOf,
} from "./board-page";
import { KNOWN_BUGS } from "./rules";

const bug = (name: keyof typeof KNOWN_BUGS) => name;
const FIRST_LEAGUE = ".ltile:enabled .disc";

test.beforeEach(({ page }) => openBoardAndWaitForReact(page));

test.describe("desktop", () => {
  test.use(DESKTOP);

  test.fail(bug("a first pick moves the search box"), async ({ page }) => {
    const search = page.locator(CONTROLS.search);
    const before = await search.boundingBox();
    await page.locator(CONTROLS["Filters button"]).click();
    await page.locator(FIRST_LEAGUE).first().click();
    await skipToSettledPage(page);
    expect((await search.boundingBox())?.x).toBeCloseTo(before?.x ?? 0, 0);
  });

  test.fail(bug("an opened row out of sight adds blank space under the board"), async ({ page }) => {
    const spaceUnderBoard = () =>
      page.evaluate(() => {
        const boardBottom = document.querySelector("main")!.getBoundingClientRect().bottom;
        return document.documentElement.scrollHeight - window.scrollY - boardBottom;
      });
    const before = await spaceUnderBoard();
    await page.locator(CONTROLS.row).nth(9).click();
    await page.locator(".grid").evaluate((table) => table.scrollTo(0, 0));
    await skipToSettledPage(page);
    expect(await spaceUnderBoard()).toBeCloseTo(before, 0);
  });

  test.fail(bug("opening a row below an open one pulls it up"), async ({ page }) => {
    const rows = page.locator(CONTROLS.row);
    await tapOn(page, rows.nth(0));
    await skipToSettledPage(page);
    const before = await topOf(rows.nth(1));
    await tapOn(page, rows.nth(1));
    await skipToSettledPage(page);
    expect(await topOf(rows.nth(1))).toBeCloseTo(before, 0);
  });

  test.fail("+EV only applies and leaves the popup open", async ({ page }) => {
    await page.locator(CONTROLS["Filters button"]).click();
    await skipToSettledPage(page);
    await tapOn(page, page.locator(CONTROLS["+EV only"]));
    await skipToSettledPage(page);
    expect(await page.locator(CONTROLS["+EV only"]).getAttribute("aria-pressed")).toBe("true");
    expect(await page.locator(POPUP).count()).toBe(1);
  });

  test("Esc after a click on a category closes the popup", async ({ page, browserName }) => {
    const safariOnMac = browserName === "webkit" && process.platform === "darwin";
    test.fail(safariOnMac, "Safari on a Mac gives a clicked button no focus");
    await page.locator(CONTROLS["Filters button"]).click();
    await page.locator(CONTROLS.category).nth(1).click();
    await page.keyboard.press("Escape");
    await skipToSettledPage(page);
    expect(await page.locator(POPUP).count()).toBe(0);
  });

  test.fail("Esc after a click on the popup's empty space closes it", async ({ page }) => {
    await page.locator(CONTROLS["Filters button"]).click();
    await skipToSettledPage(page);
    const lastCategory = await page.locator(CONTROLS.category).last().boundingBox();
    if (!lastCategory) throw new Error("the popup has no categories");
    await page.mouse.click(lastCategory.x + 20, lastCategory.y + lastCategory.height + 40);
    expect(await page.locator(POPUP).count()).toBe(1);
    await page.keyboard.press("Escape");
    await skipToSettledPage(page);
    expect(await page.locator(POPUP).count()).toBe(0);
  });

  test.fail("/ goes to the board's search while the popup shows Leagues", async ({ page }) => {
    await page.locator(CONTROLS["Filters button"]).click();
    await page.keyboard.press("/");
    await skipToSettledPage(page);
    expect(await page.locator(CONTROLS.search).evaluate((e) => e === document.activeElement)).toBe(true);
  });

  test.fail("Esc right after opening closes the popup", async ({ page }) => {
    await page.locator(CONTROLS["Filters button"]).click();
    await expect(page.locator(POPUP)).toBeVisible();
    await page.keyboard.press("Escape");
    await skipToSettledPage(page);
    expect(await page.locator(POPUP).count()).toBe(0);
  });
});

test.describe("phone", () => {
  test.use(PHONE);

  test.fail(bug("a pick pushes the phone's category tabs sideways"), async ({ page }) => {
    await page.locator(CONTROLS["Filters button"]).click();
    await skipToSettledPage(page);
    const games = page.locator(CONTROLS.category).nth(1);
    const before = await games.boundingBox();
    await page.locator(FIRST_LEAGUE).first().click();
    await skipToSettledPage(page);
    expect((await games.boundingBox())?.x).toBeCloseTo(before?.x ?? 0, 0);
  });

  test.fail(
    bug("closing the popup scrolls the page to a half-hidden Filters button"),
    async ({ page }) => {
      const filters = page.locator(CONTROLS["Filters button"]);
      const bottom = await filters.evaluate((button) => button.getBoundingClientRect().bottom);
      await page.evaluate((y) => window.scrollTo(0, y), bottom - 12);
      const before = await page.evaluate(() => window.scrollY);
      const box = await filters.boundingBox();
      await page.touchscreen.tap((box?.x ?? 0) + 30, 6);
      await skipToSettledPage(page);
      await tapOn(page, page.locator(CONTROLS["popup ×"]));
      await skipToSettledPage(page);
      expect(await page.evaluate(() => window.scrollY)).toBeCloseTo(before, 0);
    },
  );

  test.fail(
    bug("sorting with a row open replays its opening, which can scroll the page"),
    async ({ page }) => {
      await tapOn(page, page.locator(CONTROLS.row).first());
      await skipToSettledPage(page);
      await page.evaluate(() => {
        document.addEventListener("animationstart", (event) => {
          if (event.animationName === "unfold") document.body.dataset.replayed = "yes";
        });
      });
      await tapOn(page, page.locator(CONTROLS.sort).first());
      await skipToSettledPage(page);
      expect(await page.locator("body").getAttribute("data-replayed")).toBeNull();
    },
  );

  test("in Safari, opening the row above an open last row pushes it down", async ({
    page,
    browserName,
  }) => {
    test.fail(browserName === "webkit", bug("in Safari, opening the row above an open last row pushes it down"));
    await tapOn(page, page.locator(CONTROLS["+EV only"]));
    await scrollToEnd(page);
    const rows = page.locator(CONTROLS.row);
    await tapOn(page, rows.last());
    await skipToSettledPage(page);
    await scrollToEnd(page);
    const above = rows.nth((await rows.count()) - 2);
    const before = await topOf(above);
    await tapOn(page, above);
    await skipToSettledPage(page);
    expect(await topOf(above)).toBeCloseTo(before, 0);
  });

  test("a swipe down closes the popup", async ({ page, browserName }) => {
    test.skip(browserName === "webkit", "only Chrome takes real touch drags");
    test.fail();
    await page.locator(CONTROLS["Filters button"]).click();
    await skipToSettledPage(page);
    const heading = await centreOf(page.locator(".phead h3"));
    await dragInChrome(page, heading, { x: heading.x, y: heading.y + 400 });
    await skipToSettledPage(page);
    expect(await page.locator(POPUP).count()).toBe(0);
  });

  test.fail(bug("a tapped control keeps its hover style on a phone"), async ({ page }) => {
    await page.locator(CONTROLS["Filters button"]).click();
    await page.locator(CONTROLS.category).nth(3).click();
    await skipToSettledPage(page);
    await tapOn(page, page.locator(CONTROLS["league heading"]).first());
    await skipToSettledPage(page);
    const option = page.locator(CONTROLS.option).nth(1);
    const colour = () => option.evaluate((row) => getComputedStyle(row).backgroundColor);
    const before = await colour();
    await tapOn(page, option);
    await skipToSettledPage(page);
    await tapOn(page, option);
    await page.waitForTimeout(400);
    expect(await colour()).toBe(before);
  });

  test.fail("an unpicked league keeps no grey ring", async ({ page }) => {
    await tapOn(page, page.locator(CONTROLS["Filters button"]));
    await skipToSettledPage(page);
    const league = page.locator(FIRST_LEAGUE).first();
    const ring = () => league.evaluate((circle) => getComputedStyle(circle).boxShadow);
    const before = await ring();
    await tapOn(page, league);
    await skipToSettledPage(page);
    await tapOn(page, league);
    await skipToSettledPage(page);
    await expect(page.locator(".ltile[aria-checked=true]")).toHaveCount(0);
    expect(await ring()).toBe(before);
  });
});

test.describe("phone sideways", () => {
  test.use(PHONE_SIDEWAYS);

  test("in Chrome, a table that grows scrolls a page that was at its end", async ({ page, browserName }) => {
    test.fail(browserName === "chromium", bug("in Chrome, a table that grows scrolls a page that was at its end"));
    const pressEvOnly = () =>
      page.locator(CONTROLS["+EV only"]).evaluate((button: HTMLElement) => button.click());
    await page.locator(CONTROLS.search).fill("CLE");
    await skipToSettledPage(page);
    await scrollToEnd(page);
    await pressEvOnly();
    await skipToSettledPage(page);
    await scrollToEnd(page);
    const before = await page.evaluate(() => window.scrollY);
    await pressEvOnly();
    await skipToSettledPage(page);
    expect(await page.evaluate(() => window.scrollY)).toBe(before);
  });

  test.fail(bug("the popup runs off a phone held sideways"), async ({ page }) => {
    await page.locator(CONTROLS["Filters button"]).click();
    await skipToSettledPage(page);
    const right = await page.locator(POPUP).evaluate((popup) => popup.getBoundingClientRect().right);
    expect(right).toBeLessThanOrEqual(PHONE_SIDEWAYS.viewport.width);
  });
});
