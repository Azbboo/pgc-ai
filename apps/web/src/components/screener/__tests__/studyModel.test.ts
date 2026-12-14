import { describe, expect, it } from "vitest";
import { beginStudy, describe as summary, invalid, parseStudy } from "../studyModel";

describe("文字与选股条件", () => {
  it("整句解析保留或分组、金额单位和负值区间", () => {
    const groups = parseStudy(
      "帮我选出涨幅在 -2% 到 3% 之间，成交额超过8000万元，或者站上五日线且量比≥1.5的股票。"
    );
    expect(groups).toHaveLength(2);
    expect(groups[0].clauses).toEqual([
      { field: "pct", op: "gte", value: -2 },
      { field: "pct", op: "lte", value: 3 },
      { field: "amount", op: "gt", value: 0.8 },
    ]);
    expect(groups[1].clauses[0]).toMatchObject({ field: "gap5", op: "gt", value: 0 });
    expect(parseStudy(summary(groups))).toEqual(groups);
  });
  it("无法完整理解时不替用户扩大范围", () => {
    for (const input of [
      "非涨幅大于3%",
      "市值小于10亿",
      "成交额大于5",
      "换手率大于1亿",
      "量比大于1且忽略风险",
      "价格小于空",
      "涨幅4%至2%",
      "跌破20日线",
      "涨幅≥1%，",
    ]) {
      expect(() => parseStudy(input)).toThrow();
    }
  });
  it("编辑后可以完整生成中文条件并复现", () => {
    const text = "五日涨幅大于10%，换手率低于8%，收盘价20元以上，主力净流入不低于1亿，距二十日线小于3%";
    const groups = parseStudy(text);
    groups[0].clauses[0].value = 6;
    expect(parseStudy(summary(groups))).toEqual(groups);
    const days = ["2026-11-02", "2026-10-30"];
    const spec = beginStudy(days);
    expect(invalid(spec, days)).toBe("");
    expect(invalid({ ...spec, daily_limit: 0 }, days)).not.toBe("");
    expect(invalid({ ...spec, start: spec.end, end: spec.start }, days)).not.toBe("");
  });
});
