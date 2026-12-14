import { describe, expect, it } from "vitest";
import { nextQuoteOrder, orderQuotes } from "../watchlistOrder";

describe("Quote list sorting", () => {
  it("sorts prices without mutating the live feed or moving missing quotes to the top", () => {
    const rows = [
      { price: null }, { price: 2 }, { price: undefined }, { price: 7 }, { price: Number.NaN },
    ];
    const desc = nextQuoteOrder(null, "price");
    const asc = nextQuoteOrder(desc, "price");
    expect(orderQuotes(rows, desc).map((r) => r.price)).toEqual([7, 2, null, undefined, Number.NaN]);
    expect(orderQuotes(rows, asc).map((r) => r.price)).toEqual([2, 7, null, undefined, Number.NaN]);
    expect(orderQuotes(rows, nextQuoteOrder(asc, "price"))).toBe(rows);
    expect(rows[0].price).toBeNull();
  });

  it("preserves server order among ties and starts popularity ranks at one", () => {
    const rows = [{ change: 1, rank: 3 }, { change: -2, rank: 1 }, { change: 1, rank: 2 }];
    const change = nextQuoteOrder(null, "change");
    expect(orderQuotes(rows, change).map((r) => r.rank)).toEqual([3, 2, 1]);
    const rank = nextQuoteOrder(change, "rank");
    expect(orderQuotes(rows, rank).map((r) => r.rank)).toEqual([1, 2, 3]);
    expect(orderQuotes(rows, nextQuoteOrder(rank, "rank")).map((r) => r.rank)).toEqual([3, 2, 1]);
  });
});
