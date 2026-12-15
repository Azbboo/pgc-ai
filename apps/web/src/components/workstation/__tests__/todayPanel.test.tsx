import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Plan } from "@/components/trade/journal";
import type { RollingDayPulse } from "@/types/core";
import { personalBrief } from "../dayBrief";
import { DayNumbers } from "../TodayPanel";

beforeEach(() => { vi.stubGlobal("React", React); });
afterEach(() => vi.unstubAllGlobals());

it("extracts plan metadata without changing the underlying thesis", () => {
  const goal = "【S级·短线主线与分歧低吸】AI精选自动 · 观察中 · 【A级·趋势】观察中 · 缩量回踩【证据】";
  const plan = { goal, source: "AI精选自动", status: "观察中", symbol: "600410.SH", id: "p" } as Plan;
  expect(personalBrief(undefined, [plan], [])[0]).toMatchObject({
    text: "缩量回踩【证据】", badge: "观察中", source: "AI精选自动", priority: 2,
  });
  expect(plan.goal).toBe(goal);
  const manual = { ...plan, status: "跌破防守", goal: "【风险】重新核查 · 观察中" };
  expect(personalBrief(undefined, [manual], [])[0]).toMatchObject({
    text: manual.goal, badge: "跌破防守", priority: 0,
  });
});

it("removes a spaced grade prefix and keeps bracketed research in the goal", () => {
  const goal = "【S级 · 短线主线与分歧低吸】受益「[国信证券·增持]...」";
  const plan = { goal, status: "观察中", symbol: "600410.SH", id: "p" } as Plan;
  expect(personalBrief(undefined, [plan], [])[0].text).toBe("受益「[国信证券·增持]...」");
  expect(plan.goal).toBe(goal);
});

it("colors changes by meaning, keeps real zeroes, and uses independent gradients", () => {
  const days = [
    { iso: "2026-12-14", shClose: 3200, zt: 8, dt: 3, amtYi: 1010 },
    { iso: "2026-12-15", shClose: 3210, zt: 9, dt: 27, amtYi: 1000 },
  ] as RollingDayPulse[];
  const html = renderToStaticMarkup(<DayNumbers days={days} />);
  expect(html).toContain('class="text-up">+10.00');
  expect(html).toContain('class="text-down">-10');
  expect(html).toContain('class="text-up">+1<');
  expect(html).toContain('class="text-gold">+24<');
  expect(new Set(html.match(/linearGradient id="[^"]+"/g)).size).toBe(4);
  const improved = renderToStaticMarkup(<DayNumbers days={[days[0], { ...days[1], dt: 0 }]} />);
  expect(improved).toContain('class="text-statusSuccess">-3<');
  const unchanged = renderToStaticMarkup(<DayNumbers days={[days[0], { ...days[1], dt: 3 }]} />);
  expect(unchanged).toContain('class="text-ink2">0<');
  const missing = renderToStaticMarkup(<DayNumbers days={[days[0], { ...days[1], missingFields: ["dt"] }]} />);
  expect(missing).toContain('class="text-ink2">--');
});
