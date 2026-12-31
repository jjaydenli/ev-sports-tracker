import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

import { CONTROLS, DESKTOP, openBoardAndWaitForReact, PHONE, skipToSettledPage } from "./board-page";

const EXPANDED_ROW = "aria-conditional-attr";
const HEADING_ORDER = "heading-order";

async function axeViolations(page: Page, allowed: string[] = []): Promise<string[]> {
  const { violations } = await new AxeBuilder({ page }).disableRules(allowed).analyze();
  return violations.map(({ id }) => id);
}

for (const [name, size] of Object.entries({ phone: PHONE, desktop: DESKTOP })) {
  test.describe(name, () => {
    test.use(size);
    test.beforeEach(({ page }) => openBoardAndWaitForReact(page));

    test("the board has no new accessibility problem", async ({ page }) => {
      expect(await axeViolations(page, [EXPANDED_ROW])).toEqual([]);
    });

    test("the open popup has no new accessibility problem", async ({ page }) => {
      await page.locator(CONTROLS["Filters button"]).click();
      await skipToSettledPage(page);
      expect(await axeViolations(page, [EXPANDED_ROW, HEADING_ORDER])).toEqual([]);
    });

    test.fail("a row may carry aria-expanded", async ({ page }) => {
      expect(await axeViolations(page)).not.toContain(EXPANDED_ROW);
    });
  });
}

test.describe("phone", () => {
  test.use(PHONE);

  test.fail("the popup's headings are in order", async ({ page }) => {
    await openBoardAndWaitForReact(page);
    await page.locator(CONTROLS["Filters button"]).click();
    await skipToSettledPage(page);
    expect(await axeViolations(page)).not.toContain(HEADING_ORDER);
  });
});
