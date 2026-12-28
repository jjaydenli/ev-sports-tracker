import { existsSync } from "node:fs";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { BoardTable, Detail } from "@/components/BoardTable";
import { type BoardRow, F, PRICED_BOOKS } from "@/lib/board";

function render(row: BoardRow): string {
  return renderToStaticMarkup(createElement(BoardTable, { rows: [row], teamNames: {} }));
}

function boldPrices(row: BoardRow): string[] {
  return [...render(row).matchAll(/<span class="on">([^<]*)<\/span>/g)].map(([, price]) => price);
}

function renderDetail(row: BoardRow): string {
  return renderToStaticMarkup(createElement(Detail, { row }));
}

const coinFlip = {
  [F.league]: "NBA",
  [F.player]: "Zach Edey",
  [F.market]: "rebounds",
  [F.line]: 7.5,
  [F.side]: "O/U",
  [F.hitPct]: 50,
  [F.betrBreakevenPct]: 54.55,
  [F.fdOver]: -110,
  [F.fdUnder]: -120,
};

describe("the picked side's price", () => {
  it("is bold on neither side of a coin flip", () => {
    expect(boldPrices(coinFlip)).toEqual([]);
  });

  it("is bold on the picked side only", () => {
    expect(boldPrices({ ...coinFlip, [F.side]: "under" })).toEqual(["-120"]);
    expect(boldPrices({ ...coinFlip, [F.side]: "over" })).toEqual(["-110"]);
  });
});

describe("the sportsbooks' logos", () => {
  it("are files the page ships", () => {
    const pricedByEveryBook = { ...coinFlip, [F.dkOver]: -110, [F.tsbOver]: -110 };
    const logos = [...render(pricedByEveryBook).matchAll(/<img src="([^"]+)"/g)].map(([, src]) => src);
    expect(logos).toHaveLength(PRICED_BOOKS.length);
    expect(logos.filter((src) => !existsSync(`public${src}`))).toEqual([]);
  });
});

describe("a book price's hover", () => {
  it("shows the sportsbook's vig on hover", () => {
    const impliedPcts = [(110 / 210) * 100, (120 / 220) * 100];
    const vig = (impliedPcts[0] + impliedPcts[1] - 100).toFixed(1);
    expect(render(coinFlip)).toContain(`data-tip="${vig}% vig"`);
  });
});

describe("a shaky Hit %", () => {
  const row = {
    [F.league]: "NBA",
    [F.player]: "Derrick White",
    [F.market]: "rebounds",
    [F.line]: 7.5,
    [F.side]: "over",
    [F.hitPct]: 65.18,
    [F.betrBreakevenPct]: 54.55,
    [F.dkOver]: -290,
    [F.fdOver]: -102,
    [F.fdUnder]: -130,
  };
  const FAR_APART = { DraftKings: 69.49, FanDuel: 47.18, "theScore Bet": 78.86 };
  const REASON = "Sportsbooks disagree: 47% to 79%.";

  function hitCell(chances: Record<string, number>): string {
    const cell = render({ ...row, [F.hitPctByBook]: chances }).match(/<span class="mstack"[\s\S]*?<\/td>/);
    return cell?.[0] ?? "";
  }

  it("carries the mark, and only its reason in the tip and for screen readers", () => {
    const cell = hitCell(FAR_APART);
    expect(cell).toContain('class="shaky"');
    expect(cell).toContain(`data-tip="${REASON}"`);
    expect(cell).toContain(`<span class="sr">${REASON}</span>`);
  });

  it("gives its reason in the expanded row, in place of the one-sided note", () => {
    const detail = renderDetail({ ...row, [F.hitPctByBook]: FAR_APART, [F.notTrueDevig]: true });
    expect(detail).toContain(`<p class="caveat">${REASON}</p>`);
    expect(detail).not.toContain("One-sided price");
  });

  it("leaves the one-sided note in the expanded row when nothing is shaky", () => {
    const chances = { DraftKings: 67.5, FanDuel: 62.5 };
    const detail = renderDetail({ ...row, [F.hitPctByBook]: chances, [F.notTrueDevig]: true });
    expect(detail).toContain('<p class="caveat">One-sided price, so this is an estimate.</p>');
  });

  it("is unmarked when books are 5 points apart", () => {
    const cell = hitCell({ DraftKings: 67.5, FanDuel: 62.5 });
    expect(cell).toContain('data-tip="Fair odds -187"');
    expect(cell).not.toContain("shaky");
  });
});

describe("a coin flip's expanded row", () => {
  it("gives the fair chance of either side, not of a pick", () => {
    expect(renderDetail(coinFlip)).toContain("Fair chance of either side is <b>50.00%</b>");
  });
});
