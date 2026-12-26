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
