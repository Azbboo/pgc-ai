import { describe, expect, it } from "vitest";
import { beginStudy, describe as summary, invalid, parseStudy } from "../studyModel";
import { applyStudy } from "../studyCommand";

const days = ["2026-11-04", "2026-11-02", "2026-10-30", "2026-10-29"];
const start = beginStudy(days);
const change = (text: string, spec = start) => applyStudy(text, spec, days);

describe("实验室连续修改", () => {
  it("保留原比较方向、金额单位、同组其他条件", () => {
    const add = change("再加量比至少1.5倍，换手率小于百分之５");
    const edit = change("把成交额改成８０００万", add);
    expect(summary(edit.groups)).toBe("涨幅大于3%，成交额大于0.8亿，量比不低于1.5倍，换手率小于5%");
    const range = change("将成交额调整为5至10亿元", edit);
    expect(summary(change("去掉涨幅", range).groups)).toBe(
      "成交额不低于5亿，成交额不高于10亿，量比不低于1.5倍，换手率小于5%"
    );
    expect(summary(change("成交额上限改为8亿", range).groups)).toContain("成交额不高于8亿");
    expect(change("去掉成交额", range).groups[0].clauses).toHaveLength(3);
    expect(summary(start.groups)).toBe("涨幅大于3%，成交额大于10亿");
    expect(summary(add.groups)).toContain("成交额大于10亿");
    expect(parseStudy(summary(change("成交额改为1元").groups))[0].clauses[1].value).toBe(1e-8);
  });
  it("一次修改多个参数，区间按真实交易日计数，复用选定的截止日", () => {
    const spec = change("最近3个交易日，按收盘价从低到高，每天取前8只，观察3日，双边总成本12个基点");
    expect(spec).toEqual({
      ...start,
      rank: "price",
      descending: false,
      horizon: 3,
      start: "2026-11-02",
      daily_limit: 8,
      cost_bps: 12,
    });
    expect(change("站在5日均线上方，或者收盘价低于10元，每日取15只", spec)).toEqual({
      ...spec,
      groups: parseStudy("站上五日线或股价<10"),
      daily_limit: 15,
    });
    expect(change("近2个交易日", { ...spec, end: "2026-11-02" }).start).toBe("2026-10-30");
    for (const text of [
      "最近2个交易日",
      "近61个交易日",
      "按流通市值降序",
      "每天取3只，每天取5只",
      "每天取21只",
      "观察2日",
      "总成本201基点",
      "每天取3只，",
    ]) {
      expect(() => change(text)).toThrow();
    }
  });
  it("多组选股时只修改指定组，拒绝不明确或未能全句理解的修改", () => {
    const two = change("涨幅2%至4%或成交额≥5亿");
    const more = change("第二组再加主力净流入超过500万元", two);
    expect(summary(change("第1组把涨幅改为3%至5%", more).groups)).toBe(
      "涨幅不低于3%，涨幅不高于5% 或 成交额不低于5亿，主力净流入大于0.05亿"
    );
    for (const text of [
      "去掉涨幅",
      "第一组去掉涨幅",
      "第二组把涨幅改成1%",
      "第三组再加量比大于1",
      "第一组涨幅改为3%",
      "第一组涨幅上限改为大于3%",
      "再加量比>1",
    ]) {
      expect(() => change(text, two)).toThrow();
    }
    for (const text of [
      "再加涨幅不高于3%",
      "再加成交额小于8亿",
      "再加量比大于1或收盘价>10",
      "把涨幅改成>1且涨幅<2",
      "把涨幅改成3元",
      "把成交额改成20",
      "删除收盘价",
      "再加市值大于10亿",
      "低于5日线上方",
      "站在5日线",
      "跌破二十日线",
      "量比>1，，每天取5只",
    ]) {
      expect(() => change(text)).toThrow();
    }
    expect(invalid({ ...start, groups: parseStudy("涨幅2至2") }, days)).toBe("");
    expect(invalid({ ...start, groups: parseStudy("涨幅>2且涨幅≤2") }, days)).toContain("冲突");
  });
});
