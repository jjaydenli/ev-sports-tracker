import { expect, type Page, test } from "@playwright/test";

import { centreOf, CONTROLS, dragInChrome, openBoardAndWaitForReact, PHONE, PHONE_SIDEWAYS, skipToSettledPage, tapOn, topOf } from "./board-page";
import ports from "./ports.json";

async function brightnessOfLightestFullWidthLine(page: Page): Promise<number> {
  const screenshot = (await page.screenshot()).toString("base64");
  return page.evaluate(async (png) => {
    const image = new Image();
    image.src = `data:image/png;base64,${png}`;
    await image.decode();
    const canvas = new OffscreenCanvas(image.width, image.height);
    const context = canvas.getContext("2d")!;
    context.drawImage(image, 0, 0);
    const { data } = context.getImageData(0, 0, image.width, image.height);
    const edge = Math.ceil(image.width * 0.06);
    let lightest = 0;
    for (let y = 0; y < image.height; y++) {
      let darkest = 255;
      for (let x = edge; x < image.width - edge; x++) {
        const at = (y * image.width + x) * 4;
        darkest = Math.min(darkest, data[at], data[at + 1], data[at + 2]);
      }
      lightest = Math.max(lightest, darkest);
    }
    return lightest;
  }, screenshot);
}

test.describe("phone", () => {
  test.use(PHONE);
  test.beforeEach(({ page }) => openBoardAndWaitForReact(page));

  test("a row tapped below an open one stays put", async ({ page }) => {
    const rows = page.locator(CONTROLS.row);
    await page.locator(".grid").evaluate((table) => table.scrollTo(0, 400));
    await tapOn(page, rows.nth(5));
    await skipToSettledPage(page);
    await page.locator(".grid").evaluate((table) => table.scrollBy(0, 400));
    const before = await topOf(rows.nth(6));
    await tapOn(page, rows.nth(6));
    await skipToSettledPage(page);
    await expect(rows.nth(6)).toHaveAttribute("aria-expanded", "true");
    expect(Math.abs((await topOf(rows.nth(6))) - before)).toBeLessThanOrEqual(1);
  });

  test("the keyboard's search key closes it, and × goes back to the box", async ({ page }) => {
    const search = page.locator(CONTROLS.search);
    await search.fill("a");
    await search.press("Enter");
    await expect(search).not.toBeFocused();
    await expect(search).toHaveValue("a");
    await tapOn(page, page.locator(CONTROLS["search ×"]));
    await expect(search).toHaveValue("");
    await expect(search).toBeFocused();
  });

  test("opening a row never flashes a light line", async ({ page }) => {
    const closed = await brightnessOfLightestFullWidthLine(page);
    await tapOn(page, page.locator(CONTROLS.row).first());
    const during: number[] = [];
    for (const progress of [0.05, 0.25, 0.5, 0.75, 0.95]) {
      await page.evaluate((part) => {
        for (const animation of document.getAnimations()) {
          animation.pause();
          animation.currentTime = Number(animation.effect?.getComputedTiming().endTime) * part;
        }
      }, progress);
      during.push(await brightnessOfLightestFullWidthLine(page));
    }
    await page.evaluate(() => document.getAnimations().forEach((animation) => animation.finish()));
    await skipToSettledPage(page);
    const open = await brightnessOfLightestFullWidthLine(page);
    expect(Math.max(...during)).toBeLessThanOrEqual(Math.max(closed, open) + 3);
  });

  test("the table scrolls from a drag that starts on a row", async ({ page, browserName }) => {
    test.skip(browserName === "webkit", "only Chrome takes real touch drags");
    const start = await centreOf(page.locator(CONTROLS.row).nth(2));
    await dragInChrome(page, start, { x: start.x, y: start.y - 200 });
    expect(await page.locator(".grid").evaluate((table) => table.scrollTop)).toBeGreaterThan(50);
    await expect(page.locator(`${CONTROLS.row}[aria-expanded=true]`)).toHaveCount(0);
  });

  test("dragging the odds past their end moves only the odds", async ({ page, browserName }) => {
    test.skip(browserName === "webkit", "only Chrome takes real touch drags");
    await page.setViewportSize({ width: 320, height: 780 });
    const row = page.locator(CONTROLS.row).first();
    const leftOf = (selector: string) =>
      row.locator(selector).first().evaluate((cell) => cell.getBoundingClientRect().left);
    const before = [await leftOf(".sticky-col"), await leftOf(".metric")];
    const odds = await centreOf(row.locator(".odds"));
    await dragInChrome(page, { x: 300, y: odds.y }, { x: 20, y: odds.y });
    expect(await row.locator(".odds-row").evaluate((prices) => prices.scrollLeft)).toBeGreaterThan(0);
    expect([await leftOf(".sticky-col"), await leftOf(".metric")]).toEqual(before);
    expect(await page.evaluate(() => window.scrollX)).toBe(0);
  });
});

for (const width of [700, 1440]) {
  test(`a row reached by keyboard shows its outline at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await openBoardAndWaitForReact(page);
    const row = page.locator(CONTROLS.row).first();
    const look = () =>
      row.evaluate((tableRow) => {
        const { outlineStyle, outlineColor } = getComputedStyle(tableRow);
        return [outlineStyle, outlineColor, getComputedStyle(tableRow.querySelector("td")!).boxShadow];
      });
    const before = await look();
    await page.keyboard.press("Tab");
    await row.focus();
    await skipToSettledPage(page);
    const [outlineStyle, outlineColor, boxShadow] = await look();
    expect(width <= 720 ? outlineStyle : boxShadow).not.toBe("none");
    expect([outlineColor, boxShadow]).not.toEqual(before.slice(1));
  });
}

test("turning a phone sideways never flashes the row dividers", async ({ page }) => {
  await page.setViewportSize(PHONE.viewport);
  await openBoardAndWaitForReact(page);
  await page.setViewportSize(PHONE_SIDEWAYS.viewport);
  const fadingDividers = await page.evaluate(
    () =>
      new Promise<number>((resolve) =>
        requestAnimationFrame(() =>
          resolve(
            document
              .getAnimations()
              .filter((a) => a instanceof CSSTransition && a.transitionProperty.startsWith("border"))
              .length,
          ),
        ),
      ),
  );
  expect(fadingDividers).toBe(0);
});

test.describe("phone sideways", () => {
  test.use({ ...PHONE_SIDEWAYS, isMobile: true });

  test("a tapped row keeps no hover outline", async ({ page }) => {
    await openBoardAndWaitForReact(page);
    const row = page.locator(CONTROLS.row).first();
    const outline = () =>
      row.locator("td").first().evaluate((cell) => getComputedStyle(cell).boxShadow);
    const before = await outline();
    await tapOn(page, row);
    await skipToSettledPage(page);
    expect(await outline()).toBe(before);
  });
});

test("an empty board says why, with no page error", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.goto(`http://127.0.0.1:${ports.emptyBoard}/`);
  await expect(page.locator(".empty")).toHaveText("No Betr props right now");
  await expect(page.locator(CONTROLS["Filters button"])).toHaveCount(0);
  expect(pageErrors).toEqual([]);
});
