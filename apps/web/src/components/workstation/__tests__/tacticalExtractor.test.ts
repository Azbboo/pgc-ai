import { describe, expect, it } from "vitest";
import { extractTacticalFromText as extract } from "../tacticalExtractor";
import { buildAnchorTactical, validTacticalDraft } from "../tacticalModel";

describe("仅采用明确标注的三个价位", () => {
  it.each(["-", "~", "～", "至", "到", "—", "–"])("识别 %s 分隔的观察区间和加粗标记", (separator) => {
    expect(extract("**观察区间**：23.10 " + separator + " 23.60元，防守位 22.38，第一目标：26.56", 23.48))
      .toEqual({ low: 23.1, high: 23.6, stop: 22.38, target: 26.56 });
  });
  it("支持单点、换行、先给目标以及两位小数取整", () => {
    expect(extract("上看 28.777元\n承接位：23.48元\n破位止损 22.123"))
      .toEqual({ low: 23.48, high: 23.48, stop: 22.12, target: 28.78 });
    expect(extract("低吸区间 23.10元至23.60元；失效位22.5，压力目标27", 23.48))
      .toEqual({ low: 23.1, high: 23.6, stop: 22.5, target: 27 });
  });
  it.each([
    "23.48，防守22，止盈26",
    "买点23.48，目标26",
    "低吸位23.48，止损22",
    "入场位23.48，防守线23.48，止盈价26",
    "入场位23.48，防守线23.49，止盈价26",
    "买点23.48，止损22，目标23.48",
    "关注区间24-23，防守22，目标25",
    "触发价23.48，防守23.479，止盈25",
    "低吸价23.48，防守22，目标23.481",
    "观察位+10%，止损9，目标11",
    "介入区间23.1–23.6%，防守22，目标25",
    "触发位23，防守22，目标50亿",
    "入场价2026年，止损价2000，目标价2200",
    "观察价23.48，止损价0，目标26",
    "入场价23，止损价-1，目标25",
    "触发位23，防守22，目标1000000",
  ])("拒绝缺项、非价格、倒置或舍入后重叠的点位 %s", (reply) => {
    expect(extract(reply)).toBeNull();
  });
  it.each(Array.from("%％亿万股手天日周月年板倍家分点"))("不截取带单位 %s 的数字前缀", (unit) => {
    expect(extract("观察位23.48" + unit + "，止损20，目标30")).toBeNull();
    expect(extract("介入价23.48，止损20，目标30.55 " + unit)).toBeNull();
  });
  it.each([
    "入场区间3632-3650，止损3500，目标3800",
    "触发位10，防守9，目标13",
    "买点23.48，止损15，目标26",
    "观察位23.48，止损20，目标60",
  ])("结合个股价格排除量级不符的引用 %s", (reply) => {
    expect(extract(reply, 23.48)).toBeNull();
  });
});

describe("竞价和主线推演", () => {
  it("按分取整并保留严格顺序", () => {
    expect(buildAnchorTactical(23.48)).toEqual({ low: 23.13, high: 23.48, stop: 22.07, target: 27 });
    expect(buildAnchorTactical(1)).toEqual({ low: 0.99, high: 1, stop: 0.94, target: 1.15 });
    expect(buildAnchorTactical(0.1)).toEqual({ low: 0.1, high: 0.1, stop: 0.09, target: 0.12 });
    for (const n of [0, -1, NaN, Infinity, 0.01, 999999]) expect(buildAnchorTactical(n)).toBeNull();
  });
  it("拒绝缺项、非有限值、超过上限和不合法顺序", () => {
    const levels = { low: 20, high: 21, stop: 19, target: 22 };
    expect(validTacticalDraft(levels)).toBe(true);
    for (const patch of [{ high: undefined }, { low: NaN }, { stop: -1 }, { stop: 20 }, { target: Infinity }, { target: 1e6 }])
      expect(validTacticalDraft({ ...levels, ...patch })).toBe(false);
  });
});
