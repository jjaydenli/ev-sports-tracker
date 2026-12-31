import { expect, test } from "@playwright/test";

import {
  CONTROLS,
  type Control,
  DESKTOP,
  type Kind,
  openBoardAndWaitForReact,
  PHONE,
  PHONE_SIDEWAYS,
  readPage,
  scrollToEnd,
  skipToSettledPage,
  tapWithoutScrolling,
} from "./board-page";
import { newlyBrokenRules, type Visit } from "./rules";

const SEED = Number(process.env.SEED ?? 1);
const TAPS = 150;
const MOST_TAPS = 400;
const TAPS_PER_VISIT = 50;
const SEARCH_WORDS = ["nba", "reb", "over", "zzz"];

function mulberry32(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let mixed = Math.imul(state ^ (state >>> 15), 1 | state);
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed;
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 2 ** 32;
  };
}

const newVisit = (): Visit => ({ lastOpenedRow: null, firstLooks: new Map() });
const canTap = (control: Control) => control.reachable && control.kind !== "GitHub link";

for (const [name, size] of Object.entries({ phone: PHONE, "phone sideways": PHONE_SIDEWAYS, desktop: DESKTOP })) {
  test.describe(name, () => {
    test.use(size);

    test("random taps keep every rule", async ({ page }) => {
      const pageErrors: string[] = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      const random = mulberry32(SEED);
      const pickFrom = <T,>(items: T[]) => items[Math.floor(random() * items.length)];
      const kindsHere = (Object.keys(CONTROLS) as Kind[]).filter(
        (kind) => kind !== "GitHub link" && (kind !== "popup ×" || name === "phone"),
      );
      const taps = Object.fromEntries(kindsHere.map((kind) => [kind, 0])) as Record<Kind, number>;
      let history: string[] = [];
      let visit = newVisit();
      let tapAgain: Control[] = [];

      const closesPopup: Kind = name === "phone" ? "popup's Show props" : "Filters button";
      const visitStarts: Kind[][] = [
        [],
        ["search", "Filters button"],
        ["Filters button", "option", closesPopup],
      ];
      const neverTapped = () => kindsHere.filter((kind) => taps[kind] === 0);

      for (let tap = 0; tap < TAPS || (neverTapped().length && tap < MOST_TAPS); tap++) {
        if (tap % TAPS_PER_VISIT === 0) {
          await openBoardAndWaitForReact(page);
          history = [];
          visit = newVisit();
          tapAgain = [];
        }
        const visitNumber = Math.floor(tap / TAPS_PER_VISIT);
        const scripted = visitStarts[visitNumber % visitStarts.length][tap % TAPS_PER_VISIT];
        const scroll = scripted ? 1 : random();
        if (scroll < 0.1) await page.evaluate(() => window.scrollTo(0, 150));
        else if (scroll < 0.2) await page.evaluate(() => document.querySelector(".grid")?.scrollBy(0, 400));
        else if (scroll < 0.3) await scrollToEnd(page);

        let before = await readPage(page);
        if (!before.controls.some(canTap)) {
          await page.evaluate(() => window.scrollTo(0, 0));
          before = await readPage(page);
        }
        const offScreen = neverTapped().find((kind) =>
          before.controls.some((control) => control.kind === kind && !canTap(control)),
        );
        if (offScreen && !scripted) {
          await page.locator(CONTROLS[offScreen]).first().evaluate((e) => e.scrollIntoView({ block: "center" }));
          before = await readPage(page);
        }
        const reachable = before.controls.filter(canTap);
        const kinds = [...new Set(reachable.map((control) => control.kind))];
        const fewestTaps = Math.min(...kinds.map((kind) => taps[kind]));
        const leastTapped = kinds.filter((kind) => taps[kind] === fewestTaps);
        const next = scripted ? undefined : tapAgain.pop();
        const repeated: Control | undefined = reachable.find(
          (control) => control.kind === next?.kind && control.name === next.name,
        );
        const kind: Kind = scripted ?? repeated?.kind ?? pickFrom(random() < 0.9 ? leastTapped : kinds);
        const tapped: Control = repeated ?? pickFrom(reachable.filter((control) => control.kind === kind));

        await tapWithoutScrolling(page, tapped.tapX, tapped.tapY);
        taps[kind] += 1;
        if (kind === "row") visit.lastOpenedRow = tapped.name === before.openRow ? null : tapped.name;
        let step = `${kind} "${tapped.name}"`;
        if (kind === "search" || kind === "popup search") {
          const word = pickFrom(SEARCH_WORDS);
          await page.keyboard.type(word);
          step += ` and typed "${word}"`;
        }
        await skipToSettledPage(page);

        const after = await readPage(page);
        const now = after.controls.find((control) => control.kind === kind && control.name === tapped.name);
        const switched = now && now.state !== tapped.state;
        if (switched && !repeated && random() < 0.3) tapAgain = [tapped, tapped];
        const broken = [...pageErrors, ...newlyBrokenRules(before, after, tapped, visit)];
        expect(broken, `seed ${SEED}, ${step}\nafter: ${history.join("\n       ")}`).toEqual([]);
        history.push(step);
      }
      expect(neverTapped(), "kinds of control never tapped").toEqual([]);
    });
  });
}
