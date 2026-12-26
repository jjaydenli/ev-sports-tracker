import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { BoardTable } from "@/components/BoardTable";
import { type BoardRow, F } from "@/lib/board";

function render(row: BoardRow): string {
  return renderToStaticMarkup(createElement(BoardTable, { rows: [row], teamNames: {} }));
}

function boldPrices(row: BoardRow): string[] {
  return [...render(row).matchAll(/<span class="on">([^<]*)<\/span>/g)].map(([, price]) => price);
}

describe("the picked side's price", () => {
  const coinFlip = {
    [F.league]: "NBA",
    [F.player]: "Zach Edey",
    [F.market]: "rebounds",
    [F.line]: 7.5,
    [F.side]: "O/U",
    [F.fdOver]: -110,
    [F.fdUnder]: -120,
  };

  it("is bold on neither side of a coin flip", () => {
    expect(boldPrices(coinFlip)).toEqual([]);
  });

  it("is bold on the picked side only", () => {
    expect(boldPrices({ ...coinFlip, [F.side]: "under" })).toEqual(["-120"]);
    expect(boldPrices({ ...coinFlip, [F.side]: "over" })).toEqual(["-110"]);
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
  const REASON = "Sportsbooks disagree: 47% to 79%.";

  function hitCell(chances: Record<string, number>): string {
    const cell = render({ ...row, [F.hitPctByBook]: chances }).match(/<span class="mstack"[\s\S]*?<\/td>/);
    return cell?.[0] ?? "";
  }

  it("carries the mark, and only its reason in the tip", () => {
    const cell = hitCell({ DraftKings: 69.49, FanDuel: 47.18, ESPN: 78.86 });
    expect(cell).toContain('class="shaky"');
    expect(cell).toContain(`data-tip="${REASON}"`);
  });

  it("is unmarked when books are 5 points apart", () => {
    const cell = hitCell({ DraftKings: 67.5, FanDuel: 62.5 });
    expect(cell).toContain('data-tip="Fair odds -187"');
    expect(cell).not.toContain("shaky");
  });
});
