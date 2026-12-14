import { describe, expect, it } from "vitest";
import { guessColumns, mapRows, parseTable, tableText, personalBatches } from "../importTable";
import { notesTable } from "../localStatement";
import type { Fill } from "../journal";

const headings = "成交时间,方向,证券代码,成交数量(股),成交价(元),备注,成交日期,客户资金号";
describe("导入交易", () => {
  it("preserves quoted cells and excludes fields outside the mapping", () => {
    const source =
      "\uFEFF" +
      headings +
      '\r\n09:31:23,买入,000002,"1,000",11.20,"分批""一"",第二行\n保留",2025-12-01,忽略';
    const table = parseTable(source);
    expect(parseTable(tableText(table))).toEqual(table);
    const [row] = mapRows(table, guessColumns(table.headers));
    expect(row).toMatchObject({
      code: "000002",
      quantity: "1,000",
      at: "2025-12-01 09:31:23",
      reason: '分批"一",第二行\n保留',
    });
    expect(Object.values(row)).not.toContain("忽略");
  });
  it("does not use a commission as the total fee or an order price as the fill", () => {
    const mapping = guessColumns(["佣金", "申报价", "委托价", "成交金额", "股票代码", "状态", "委托时间"]);
    expect(mapping).toEqual({ code: 4 });
    expect(() => mapRows(parseTable("代码,股数\n600519,3"), mapping)).toThrow();
    expect(() => parseTable("a,b\n1,2,3")).toThrow();
    expect(() => parseTable('a,b\n1,"2')).toThrow();
    expect(() => parseTable("a,b\n" + "1,2\n".repeat(201))).toThrow();
  });
  it("only extracts explicit executions from text and leaves ambiguity blank", () => {
    const data = notesTable(
      "2025年12月1日 09:31 000002 买入100股 每股11.20 总费用5\n买入又卖出 000002 12元\n600000 买入100股 000002 成交价-1"
    );
    const rows = mapRows(data, guessColumns(data.headers));
    expect(rows[0]).toMatchObject({
      at: "2025-12-1 09:31",
      price: "11.20",
      quantity: "100",
      side: "买入",
      fee: "5",
    });
    expect(rows[1]).toMatchObject({ code: "000002", price: "", side: "", quantity: "" });
    expect(rows[2]).toMatchObject({ code: "", price: "" });
  });
  it("shows active batches only, with their remaining positions in journal order", () => {
    const fills = [
      { seq: 1 },
      { seq: 9, batch: "a" },
      { seq: 2, batch: "b" },
      { seq: 4, batch: "a" },
    ] as Fill[];
    expect(personalBatches(fills).map((b) => [b.batch, b.count, b.lastSeq])).toEqual([
      ["a", 2, 9],
      ["b", 1, 2],
    ]);
  });
});
