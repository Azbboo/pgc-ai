import { describe, expect, it } from "vitest";
import type { Fill, Journal, Posting } from "../journal";
import { cashAmount, describePosting, statementEvent } from "../statement";
import { cycleHistory } from "../reviewMetrics";
import { growthProfile } from "../growthProfile";
import { periodReport, reportDays } from "../periodReport";

const stock = { symbol: "600410.SH", name: "测试" };
const draft = {
  stock,
  date: "2026-07-04T09:00",
  quantity: "200",
  previous: "100",
  amount: "1025.80",
  note: "据当期对账单",
};
const at = "2026-08-03T09:00";
const start = {
  ...stock,
  book_id: "main",
  seq: 1,
  at: "2026-07-01T10:00",
  quantity: 100,
  side: "buy",
  fee: 1,
  holding_seq: 1,
  position_after: 100,
  price: 10,
  plan: "",
  realized: null,
} as Fill;
const split: Posting = {
  ...stock,
  at: draft.date,
  book_id: "main",
  seq: 2,
  holding_seq: 1,
  category: "shares",
  previous: 100,
  quantity: 200,
};
const cash: Posting = { ...stock, at, book_id: "main", seq: 4, category: "cash", amount: "34.80" };
const sale: Fill = {
  ...start,
  side: "sell",
  seq: 3,
  quantity: 200,
  price: 7,
  position_after: 0,
  realized: 398,
  at: "2026-07-07T14:30",
};
const journal = {
  account: "actual",
  book_id: "main",
  fills: [start, sale],
  adjustments: [split, cash],
  daily: {},
} as Journal;
describe("持仓对账", () => {
  it("只提交当前类型的记录，拒绝空金额、非整数股数与未来时间", () => {
    expect(statementEvent("opening", draft, at)).toEqual({
      category: "opening",
      symbol: stock.symbol,
      at: draft.date,
      quantity: 200,
      amount: draft.amount,
      note: draft.note,
    });
    expect(statementEvent("shares", draft, at)).toEqual({
      category: "shares",
      symbol: stock.symbol,
      at: draft.date,
      previous: 100,
      quantity: 200,
      note: draft.note,
    });
    expect(statementEvent("cash", { ...draft, amount: "-1.20" }, at)).toMatchObject({
      category: "cash",
      amount: "-1.20",
    });
    for (const amount of ["", "NaN", "Infinity", "0", "0.012", "1e5"]) {
      expect(typeof statementEvent("cash", { ...draft, amount }, at)).toBe("string");
    }
    for (const quantity of ["", "100.5", "100", "0"]) {
      expect(typeof statementEvent("shares", { ...draft, quantity }, at)).toBe("string");
    }
    expect(typeof statementEvent("opening", { ...draft, date: "2026-08-04T09:01" }, at)).toBe("string");
  });
  it("调整股数后沿用原持仓轮次，卖完结束。期初带入不参与个人画像", () => {
    expect(cycleHistory([start], [split])[0].quantity).toBe(200);
    expect(cycleHistory([start, sale], [split])[0].quantity).toBe(0);
    expect(cycleHistory([start, sale], [split])[0].realized).toBe(398);
    expect(growthProfile(journal, "entry", 0, "2026-08-03")?.rounds.length).toBe(1);
    expect(
      growthProfile(
        { ...journal, fills: [{ ...start, brought_forward: true }, sale] },
        "entry",
        0,
        "2026-08-03"
      )?.rounds
    ).toEqual([]);
    expect(describePosting(split)).toContain("100 股 → 200 股");
  });
  it("分红按入账日期而非持股日期单列，补扣按实际金额扣减", () => {
    expect(reportDays(journal, "month", "2026-09-02")).toEqual(["2026-09-01", "2026-08-01", "2026-07-01"]);
    expect(periodReport(journal, "month", "2026-08-01", "2026-09-01")).toMatchObject({
      cash: 34.8,
      rows: [],
      realized: null,
    });
    expect(periodReport(journal, "month", "2026-07-01", "2026-09-01")).toMatchObject({
      cash: null,
      realized: 398,
      completed: 1,
    });
    expect(cashAmount([cash, { ...cash, seq: 5, amount: "-3.22" }, split])).toBe(31.58);
  });
});
