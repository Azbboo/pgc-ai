import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { nextSession } from "@/lib/domesticSession";
import * as daily from "../copilotReading";
import { copilotPrompts } from "../copilotPrompts";
import { CopilotStart } from "../CopilotStart";

vi.mock("../useChartQuote", () => ({ useChartQuote: () => ({ data: quote, busy: false, failed: false }) }));

let date = "2026-02-27";
const quote = {
  symbol: "600519.SH",
  name: "测试股票",
  period: "day" as const,
  is_closed_final: true,
  data_origin: "offline",
  bars: Array.from({ length: 20 }, (_, i) => ({
    iso: (date = nextSession(date)!),
    o: 10,
    l: 10,
    h: 12.5,
    c: i < 15 ? 10 : 12,
    prev: i <= 15 ? 10 : 12,
    turnoverYi: i === 19 ? 12.5 : 10,
    hasTrades: true,
  })),
};
const reading = daily.copilotReading(quote.symbol, quote)!;

beforeEach(() => {
  vi.stubGlobal("React", React);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function render(overrides?: Partial<daily.Reading> | null) {
  if (overrides !== undefined) {
    vi.spyOn(daily, "copilotReading").mockReturnValueOnce(overrides && { ...reading, ...overrides });
  }
  const html = renderToStaticMarkup(
    <CopilotStart symbol={quote.symbol} name={quote.name} disabled={false} onAsk={() => {}} />
  );
  expect(html).not.toMatch(/NaN|Infinity|undefined|\[object Object\]/);
  const values = [...html.matchAll(/<dt>(.*?)<\/dt><dd[^>]*>(.*?)<\/dd>/g)].map(([, label, n]) => [label, n]);
  const meter = html.match(/role="meter".*?(?=<\/section>)/)?.[0] ?? "";
  for (const [, percent] of meter.matchAll(/(?:width|left):([^%;"]+)%/g)) {
    expect(Number(percent)).toBeGreaterThanOrEqual(0);
    expect(Number(percent)).toBeLessThanOrEqual(100);
  }
  return { html, values, meter };
}

describe("副驾驶日线读数和价格标尺", () => {
  it("按真实日线计算三列读数，标出两根均线和收盘价", () => {
    const { html, values, meter } = render();
    expect(html).toContain('data-bias="up"');
    expect(html).toContain(date.replaceAll("-", "."));
    expect(values).toEqual([["20日偏离", "+14.29%"], ["量能变化", "+25.0%"], ["20日分位", "80%"]]);
    expect(html).toMatch(/text-gold[^>]*>80%/);
    expect(meter).toContain('aria-label="收盘价在区间内的位置"');
    expect(meter).toContain('aria-valuemin="10" aria-valuemax="12.5" aria-valuenow="12"');
    expect(meter).toMatch(/data-days="5"[^>]*left:80%[^>]*title="5日线 12.00"/);
    expect(meter).toMatch(/data-days="20"[^>]*left:20%[^>]*title="20日线 10.50"/);
    expect(meter).toMatch(/低 10.00.*5日.*20日.*高 12.50/);
  });

  it("不足五日的快照显示涨跌和成交额，不生成均线标记", () => {
    const { html, values, meter } = render({
      closed: false, count: 1, span: null, line: null, offset: null, change: -2.4,
      amountChange: null, ma5: null, ma20: null,
    });
    expect(html).toContain('data-bias="down"');
    expect(values).toEqual([["当日涨跌", "-2.40%"], ["成交额", "12.50亿"], ["1日分位", "80%"]]);
    expect(meter).toContain('aria-label="快照价在区间内的位置"');
    expect(meter).not.toContain("data-days");
  });

  it("零偏离优先于日涨幅，保留量能零值、低位提醒与边界均线", () => {
    const { html, values, meter } = render({
      day: { ...reading.day, c: 10 }, offset: 0, change: 4, amountChange: 0, position: 0, ma5: 10, ma20: 12.5,
    });
    expect(html).toContain('data-bias="flat"');
    expect(values.map(([, n]) => n)).toEqual(["0.00%", "0.0%", "0%"]);
    expect(html).toMatch(/text-gold[^>]*>0%/);
    expect(meter).toMatch(/data-days="5"[^>]*left:0%.*data-days="20"[^>]*left:100%/);
  });

  it.each([
    { position: null, high: 10, low: 10 },
    { position: 50, high: 9, low: 10 },
    { position: 70, high: Infinity },
    { position: NaN },
    { position: undefined },
    { position: 100.01 },
    { position: -0.01 },
    { day: { ...reading.day, c: NaN } },
  ])("异常区间不渲染标尺或无效数值 %#", (overrides) => {
    const { html, values } = render({ ...overrides, offset: NaN, change: null, amountChange: Infinity, amount: null });
    expect(values.map(([, n]) => n)).toEqual(["—", "—", "—"]);
    expect(html).not.toContain('role="meter"');
  });

  it.each([[NaN, Infinity], [undefined, null], [9.99, 12.51]])("跳过无效或越界均线 %#", (ma5, ma20) => {
    const { meter } = render({ ma5, ma20 });
    expect(meter).toContain("width:80%");
    expect(meter).not.toContain("data-days");
  });

  it("没有有效日线时只展示重试入口，不生成读数或标尺", () => {
    const { html, values } = render(null);
    expect(values).toEqual([]);
    expect(html).toContain("暂无有效日线数据");
    expect(html).toContain("重新读取");
    expect(html).not.toContain('role="meter"');
  });
});

describe("副驾驶提问", () => {
  it.each([
    [8.5, 0, 0, "追高还是等分歧？"],
    [0, 10, 80, "追高还是等分歧？"],
    [-2, 2, 70, "回踩均线能接吗？"],
    [-2, -1, 40, "跌破均线要走吗？"],
    [0, 0, 40, "主线板块强不强？"],
  ] as const)("涨跌 %s、偏离 %s、分位 %s 时生成三个可切换问题", (change, offset, position, first) => {
    const signal = { change, offset, position };
    const prompts = copilotPrompts(signal);
    expect(prompts).toHaveLength(3);
    expect(prompts[0]).toBe(first);
    expect(copilotPrompts(signal, true)).not.toEqual(prompts);
    expect(render(signal).html).toContain(first);
  });

  it("标尺在收起的拆解区外，战术和三个问题都直接发给副驾驶", () => {
    const ask = vi.fn();
    const spy = vi.spyOn(React, "createElement");
    const html = renderToStaticMarkup(
      <CopilotStart symbol={quote.symbol} name={quote.name} disabled={false} onAsk={ask} />
    );
    expect(html).toMatch(/role="meter".*<details class="[^"]+"><summary>查看日线结构拆解/);
    expect(html).not.toMatch(/展开日线解读|量价怎么看|走势结构|量价关系|波动区间/);
    expect(html).toMatch(/10日线.*11.00.*前5日均额.*10.00亿/);
    const labels = ["给出入场与防守点位", ...copilotPrompts(reading)];
    for (const label of labels) {
      const match = spy.mock.calls.find(([tag, , ...children]) =>
        tag === "button" && children.some((child) => typeof child === "string" && child.includes(label)));
      expect(match, label).toBeTruthy();
      (match![1] as { onClick: () => void }).onClick();
    }
    expect(ask).toHaveBeenCalledTimes(4);
    expect(ask.mock.calls[0][0]).toMatch(/测试股票.*入场区间.*防守位.*目标价/);
    expect(ask.mock.calls.slice(1).map(([q]) => q)).toEqual(labels.slice(1).map((q) => quote.name + "，" + q));
  });
});
