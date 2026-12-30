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

function textOf(html: string): string {
  return html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
}

function mutedCells(row: BoardRow): string[] {
  return [...render(row).matchAll(/<div class="book">(<span class="slash unused"[\s\S]*?)<\/div>/g)].map(
    ([, cell]) => textOf(cell),
  );
}

function renderDetail(row: BoardRow): string {
  return renderToStaticMarkup(createElement(Detail, { row, books: PRICED_BOOKS }));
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

const LENDEBORG = {
  ...coinFlip,
  [F.line]: 29.5,
  [F.side]: "over",
  [F.fdOver]: undefined,
  [F.fdUnder]: undefined,
  [F.hitPct]: 55.7,
  [F.sharpBooks]: ["DraftKings"],
  [F.hitPctByBook]: { DraftKings: 55.7 },
  [F.ladderRungs]: {
    DraftKings: [
      { line: 27.5, over_odds: -150, under_odds: null, nearest: false },
      { line: 30.5, over_odds: -105, under_odds: -125, nearest: true },
    ],
    "theScore Bet": [{ line: 34.5, over_odds: 160, under_odds: null, nearest: true }],
  },
};

describe("the picked side's price", () => {
  it("is bold on neither side of a coin flip", () => {
    expect(boldPrices(coinFlip)).toEqual([]);
  });

  it("is bold on the picked side only", () => {
    expect(boldPrices({ ...coinFlip, [F.side]: "under" })).toEqual(["-120"]);
    expect(boldPrices({ ...coinFlip, [F.side]: "over" })).toEqual(["-110"]);
  });

  it("is muted, not bold, at a sportsbook outside the average", () => {
    const over = { ...coinFlip, [F.side]: "over", [F.dkOver]: -125, [F.dkUnder]: -105 };
    const row = { ...over, [F.hitPctByBook]: { DraftKings: 53 } };
    expect(boldPrices(row)).toEqual(["-125"]);
    expect(mutedCells(row)).toEqual(["FanDuel -110 / -120"]);
  });
});

describe("a sportsbook's line that differs from Betr's", () => {
  it("is shown beside its price", () => {
    const lines = [...render(LENDEBORG).matchAll(/<span class="gapline">([^<]*)<\/span>/g)];
    expect(lines.map(([, line]) => line)).toEqual(["30.5", "34.5"]);
  });
});

describe("the sportsbooks' logos", () => {
  it("are files the page ships", () => {
    const pricedByEveryBook = { ...coinFlip, [F.dkOver]: -110, [F.tsbOver]: -110 };
    const html = render(pricedByEveryBook) + renderDetail(pricedByEveryBook);
    const logos = [...html.matchAll(/<img src="([^"]+)"/g)].map(([, src]) => src);
    expect(logos).toContain("/books/betr.webp");
    expect(logos.filter((src) => !existsSync(`public${src}`))).toEqual([]);
  });

  it("name every odds cell at every width, since one table cell spans the sportsbook columns", () => {
    const row = { ...coinFlip, [F.fdOver]: -101, [F.fdUnder]: -120, [F.dkOver]: -102, [F.dkUnder]: -118 };
    const priced = { ...row, [F.player]: "Someone Else", [F.tsbOver]: -103 };
    const html = renderToStaticMarkup(createElement(BoardTable, { rows: [row, priced], teamNames: {} }));
    const cells = [...html.matchAll(/<div class="book">([\s\S]*?)<\/div>/g)].map(([, cell]) => textOf(cell));
    expect(cells).toEqual([
      "DraftKings -102 / -118",
      "FanDuel -101 / -120",
      "theScore Bet –",
      "DraftKings -102 / -118",
      "FanDuel -101 / -120",
      "theScore Bet -103 / –",
    ]);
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

  it("gives its reason in the expanded row", () => {
    const detail = renderDetail({ ...row, [F.hitPctByBook]: FAR_APART });
    expect(detail).toContain(`<p class="caveat">${REASON}</p>`);
  });

  it("is unmarked when books are 5 points apart", () => {
    const cell = hitCell({ DraftKings: 67.5, FanDuel: 62.5 });
    expect(cell).toContain('data-tip="Fair odds -187"');
    expect(cell).not.toContain("shaky");
  });
});

describe("the expanded row's verdict", () => {
  it("gives a coin flip's chance for either side, not for a pick", () => {
    expect(renderDetail(coinFlip)).toContain(
      '<span class="verdict">Not +EV</span>Either side hits <b>50.00%</b> of the time. Betr breaks even at <b>54.55%</b>.',
    );
  });

  it("names a +EV pick's side and the sportsbooks that priced it", () => {
    const detail = renderDetail(LENDEBORG);
    expect(detail).toContain(
      '<span class="verdict good">+EV</span>Over hits <b>55.70%</b> of the time. Betr breaks even at <b>54.55%</b>.',
    );
    expect(detail).toContain('<p class="source">DraftKings only, vig removed</p>');
  });
});

describe("the expanded row's sportsbook columns", () => {
  it("read line above, the chance at Betr's line, line below", () => {
    const text = [...renderDetail(LENDEBORG).matchAll(/<td class="lines">([\s\S]*?)<\/td>/g)].map(
      ([, cell]) => textOf(cell),
    );
    expect(text).toEqual([
      "↑ Betr 29.5 ↓",
      "DraftKings 30.5 -105 / -125 55.7% 27.5 -150 / –",
      "FanDuel –",
      "theScore Bet 34.5 +160 / – nothing below 29.5",
    ]);
  });

  it("mute only a sportsbook outside the average", () => {
    const detail = renderDetail(LENDEBORG);
    expect(detail).toContain('<span class="at"><span class="whole">55.7%</span>');
    expect(detail).toContain('<span class="at unused"><span class="whole">nothing below 29.5</span>');
  });
});
