import { expect, test } from "@playwright/test";

import { centreOf, CONTROLS, DESKTOP, dragInChrome, openBoardAndWaitForReact, PHONE, POPUP, skipToSettledPage, tapOn } from "./board-page";

const FILTERS = CONTROLS["Filters button"];
const TEAMS = `${CONTROLS.category} >> text=Teams`;
const MARKETS = `${CONTROLS.category} >> text=Markets`;

test.beforeEach(({ page }) => openBoardAndWaitForReact(page));

test.describe("desktop", () => {
  test.use(DESKTOP);

  test("the table scrolls while the popup is open", async ({ page }) => {
    await page.locator(FILTERS).click();
    await skipToSettledPage(page);
    await page.mouse.move(1300, 400);
    await page.mouse.wheel(0, 300);
    await expect
      .poll(() => page.locator(".grid").evaluate((table) => table.scrollTop))
      .toBeGreaterThan(100);
    await expect(page.locator(POPUP)).toBeVisible();
  });

  test("a click on a row closes the popup and opens the row", async ({ page }) => {
    await page.locator(FILTERS).click();
    await skipToSettledPage(page);
    const row = page.locator(CONTROLS.row).nth(2);
    const box = await row.boundingBox();
    await page.mouse.click(1300, (box?.y ?? 0) + 20);
    await expect(page.locator(POPUP)).toHaveCount(0);
    await expect(row).toHaveAttribute("aria-expanded", "true");
  });

  test("/ goes to the board's search, or the popup's when it has one", async ({ page }) => {
    await page.keyboard.press("/");
    await expect(page.locator(CONTROLS.search)).toBeFocused();
    await page.locator(FILTERS).click();
    await page.locator(TEAMS).click();
    await page.keyboard.press("/");
    await expect(page.locator(CONTROLS["popup search"])).toBeFocused();
  });

  test("Esc empties the search box, then leaves it; Enter stays in it", async ({ page }) => {
    const search = page.locator(CONTROLS.search);
    await search.fill("a");
    await search.press("Enter");
    await expect(search).toBeFocused();
    await search.press("Escape");
    await expect(search).toHaveValue("");
    await expect(search).toBeFocused();
    await search.press("Escape");
    await expect(search).not.toBeFocused();
  });

  test("the search box in use shows one outline, hovered or not", async ({ page }) => {
    const search = page.locator(CONTROLS.search);
    await search.focus();
    await search.hover();
    await skipToSettledPage(page);
    const look = await page.locator(".sbox").evaluate((box) => {
      const { outlineStyle, borderTopColor } = getComputedStyle(box);
      return { outlineStyle, borderTopColor };
    });
    expect(look).toEqual({ outlineStyle: "solid", borderTopColor: "rgba(0, 0, 0, 0)" });
  });

  test("the / hint shows only in the box / goes to", async ({ page }) => {
    const boardHint = page.locator(".sbox .skey");
    await expect(boardHint).toBeVisible();
    await page.locator(FILTERS).click();
    await page.locator(TEAMS).click();
    await expect(boardHint).toBeHidden();
    await expect(page.locator(".lsearch .skey")).toBeVisible();
  });

  test("closing gives focus back to the Filters button", async ({ page }) => {
    await page.locator(FILTERS).click();
    await page.locator(CONTROLS["popup's Show props"]).click();
    await expect(page.locator(POPUP)).toHaveCount(0);
    await expect(page.locator(FILTERS)).toBeFocused();
  });

  test("removing chips moves focus to the next chip, then the Filters button", async ({ page }) => {
    await page.locator(FILTERS).click();
    await page.locator(TEAMS).click();
    await page.locator(CONTROLS["league heading"]).first().click();
    for (const team of [0, 1, 2, 3]) await page.locator(CONTROLS.option).nth(team).click();
    await page.locator(CONTROLS["popup's Show props"]).click();
    await expect(page.locator(POPUP)).toHaveCount(0);
    const chips = page.locator(CONTROLS["chip ×"]);
    await expect(chips).toHaveCount(4);
    await chips.nth(1).click();
    await expect(chips).toHaveCount(3);
    await expect(chips.nth(1)).toBeFocused();
    for (const left of [2, 1, 0]) {
      await chips.first().click();
      await expect(chips).toHaveCount(left);
    }
    await expect(page.locator(FILTERS)).toBeFocused();
  });

  test("reduced motion opens and closes without animating", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await skipToSettledPage(page);
    const longest = () =>
      page.evaluate(() =>
        Math.max(0, ...document.getAnimations().map((a) => Number(a.effect?.getComputedTiming().duration))),
      );
    await page.locator(FILTERS).click();
    await expect(page.locator(POPUP)).toBeVisible();
    expect(await longest()).toBe(0);
    await page.locator(CONTROLS["popup's Show props"]).click();
    expect(await longest()).toBe(0);
    await expect(page.locator(POPUP)).toHaveCount(0);
  });
});

test.describe("phone", () => {
  test.use(PHONE);

  test("a drag over the options scrolls and picks nothing", async ({ page, browserName }) => {
    test.skip(browserName === "webkit", "only Chrome takes real touch drags");
    await tapOn(page, page.locator(FILTERS));
    await skipToSettledPage(page);
    await tapOn(page, page.locator(MARKETS));
    await tapOn(page, page.locator(CONTROLS["league heading"]).first());
    await skipToSettledPage(page);
    const start = await centreOf(page.locator(CONTROLS.option).nth(5));
    await dragInChrome(page, start, { x: start.x, y: start.y - 120 });
    await skipToSettledPage(page);
    expect(await page.locator(".opts").evaluate((list) => list.scrollTop)).toBeGreaterThan(50);
    await expect(page.locator(`${CONTROLS.option}[aria-checked=true]`)).toHaveCount(0);
    await expect(page.locator(POPUP)).toBeVisible();
  });
});
