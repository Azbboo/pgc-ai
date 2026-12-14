import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { RollingDayPulse } from "@/types/terminal";
import { MarketIndexStrip } from "../MarketIndexStrip";

beforeEach(() => {
  vi.stubGlobal("React", React);
});
afterEach(() => {
  vi.unstubAllGlobals();
});

function strip(pulse: Partial<RollingDayPulse>) {
  const day = { iso: "2026-03-18", zt: 30, dt: 0, ...pulse } as RollingDayPulse;
  return renderToStaticMarkup(<MarketIndexStrip days={[day]} index={0} />);
}

it("宽屏情绪读数按所选日期四舍五入，涨跌停家数保留真实零值", () => {
  const html = strip({ regime: "发酵", temp: 64.7 });
  expect(html).toContain("xl:inline-flex");
  expect(html).toContain("2026-03-18 · 情绪阶段 发酵 · 温度 65° · 涨停 30 家 · 跌停 0 家");
  expect(html).toContain('class="font-mono-num">65°');
});

it.each([
  ["分歧震荡整理·去弱留强", 37, "分歧"],
  ["市场进入发酵期", 52, "发酵"],
  ["震荡整理·去弱留强", 80, "高潮"],
  ["温和修复", 37, "温和修复"],
  ["启动", 37, "启动"],
] as const)("情绪胶囊精简「%s」，悬停仍提供完整阶段描述", (regime, temp, label) => {
  const html = strip({ regime, temp });
  expect(html).toContain(`title="2026-03-18 · 情绪阶段 ${regime} · 温度 ${temp}° · 涨停 30 家 · 跌停 0 家"`);
  const visible = html.replace(/<[^>]*>/g, "");
  expect(visible).toContain(`${label}${temp}°`);
  if (regime.length > 4) expect(visible).not.toContain(regime);
});

it("温度缺测时长文案保留原有短语，不把零占位值判为冰点", () => {
  const html = strip({ regime: "震荡整理·去弱留强", temp: 0, missingFields: ["temp"] });
  expect(html.replace(/<[^>]*>/g, "")).toMatch(/震荡整理$/);
  expect(html).not.toMatch(/冰点|0°/);
});

it("区分零温度、缺测占位值和无效读数", () => {
  expect(strip({ temp: 0 })).toContain(">0°");
  const missing = strip({ regime: "分歧", temp: 0, missingFields: ["temp", "zt"] });
  expect(missing).toContain("情绪阶段 分歧 · 温度 待更新 · 涨停 待更新");
  expect(missing).not.toContain("0°");
  for (const temp of [undefined, NaN, Infinity]) {
    expect(strip({ regime: "", temp })).not.toMatch(/情绪阶段|NaN|Infinity|undefined/);
  }
});
