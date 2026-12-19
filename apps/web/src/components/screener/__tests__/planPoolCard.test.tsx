import React, { useState } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { formatPoolPatternLabel } from "@/lib/poolLabels";
import type { ResearchPoolItem } from "@/types/terminal";
import type { usePlans } from "@/components/trade/usePlans";
import { PlanPoolCard } from "../PlanPoolCard";
import { PendingPoolItem } from "../PendingPoolItem";
import { usePoolLayout } from "../usePoolLayout";

const route = vi.hoisted(() => ({ query: "", expanded: false }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(route.query), useRouter: () => ({}), usePathname: () => "/screener",
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));
vi.mock("react", async (load) => {
  const react = await load<typeof import("react")>();
  return { ...react, useState: vi.fn(react.useState) };
});

const item: ResearchPoolItem = {
  symbol: "600410.SH", code: "600410", name: "样本甲", pool_id: "p", ai_grade: "S",
  pattern_label: "情报研判·short_mainline", source_tag: "trend_leader", lifecycle_stage: "WATCHING",
  planned_pct: 15, strike_low: 13.05, strike_high: 13.52, stop_price: 11.52, target_price: 18.5,
  rr_ratio: 2, analyzed_at: "2026-12-11", audit_t1_close_pct: 0,
  ai_summary: {
    price: 13.12, pct_chg: -0.2, score: 90, industry: "", sector_zt_count: 2, vol_mult: 2,
    peak_chip: null, why_watch: "留意 event_lurk", grade_label: "WATCHING", action_rule: "", key_points: [],
    v3_gate: { passed: true, checks: [{ label: "核对", detail: "成交量放大", ok: true }] },
  },
};
const entry = { id: "pool:p", symbol: item.symbol, name: item.name, version: "v1" };
const entries = { isEnabled: true, data: [entry] } as ReturnType<typeof usePlans>;
let client: QueryClient;

beforeEach(() => {
  vi.stubGlobal("React", React);
  route.query = "";
  route.expanded = false;
  client = new QueryClient();
});
afterEach(() => {
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function card(row = item) {
  // Retain the disclosure state between static renders and invoke the real chevron handler.
  vi.mocked(useState).mockReturnValueOnce([route.expanded, (next: unknown) => {
    route.expanded = typeof next === "function" ? next(route.expanded) : Boolean(next);
  }]);
  const spy = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <PlanPoolCard item={row} inspect={vi.fn()} entries={entries} onOpenContextMenu={vi.fn()}
        onTransitionPool={vi.fn()} onUpdatePlannedPct={vi.fn()} onSyncWatchAndAlerts={vi.fn()} onDeletePool={vi.fn()} />
    </QueryClientProvider>
  );
  const toggle = spy.mock.calls.find(([tag, props]) =>
    tag === "button" && (props as { "aria-label"?: string })?.["aria-label"]?.endsWith("预案详情"));
  spy.mockRestore();
  expect(html).not.toMatch(/short_mainline|trend_leader|event_lurk|WATCHING|NaN|Infinity|undefined/);
  return { html, toggle: () => (toggle![1] as { onClick: () => void }).onClick() };
}

describe("待买预案卡片", () => {
  it("保留自动精选来源、交易简称和带单位的数字", () => {
    expect(formatPoolPatternLabel("AI精选自动")).toBe("AI精选自动");
    for (const label of ["AI精选", "AI参谋", "20cm", "T+1", "MA5", "MA10", "MA20"]) {
      expect(formatPoolPatternLabel(label)).toBe(label);
    }
    expect(formatPoolPatternLabel(" AI参谋·20cm · MA10回踩·short_mainline ")).toBe("AI参谋 · 20cm · MA10回踩 · 短线主线");
  });

  it("中文标签不显示原始代号", () => {
    expect(formatPoolPatternLabel("情报研判·short_mainline")).toBe("情报研判 · 短线主线");
    expect(formatPoolPatternLabel("trend_leader · event_lurk")).toBe("趋势中军 · 事件潜伏");
    expect(formatPoolPatternLabel("r08_weak_to_strong")).toBe("主线分歧弱转强");
    expect(formatPoolPatternLabel("custom_raw_mode")).toBe("待核对");
    expect(formatPoolPatternLabel("unknown")).toBe("待核对");
    expect(formatPoolPatternLabel("AI精选·unknown_mode·WATCHING")).toBe("AI精选 · 待核对 · 观察");
    expect(formatPoolPatternLabel(null)).toBe("");
  });

  it("选股策略和风格标签均有中文名称", () => {
    for (const key of [
      "vol_breakout", "first_board", "first_board_pullback", "mainline_leader_dip",
      "weak_to_strong", "hotmoney_resonance", "broken_board_rebound", "r08_weak_to_strong",
      "auction_hunter", "r03_leader_relay", "r09_anti_nuke", "sector_resonance_trend",
      "inst_vcp_breakout", "trend_core_dip_v2", "consumer_dividend_rotation",
      "chan_structure_buy", "breakout_pullback_vcp",
      "short_mainline", "trend_leader", "event_lurk", "SHORT_TERM", "TREND_ROTATION",
      "opportunities", "resonance",
    ]) {
      const label = formatPoolPatternLabel(key);
      expect(label, key).not.toContain("待核对");
      expect(label, key).toMatch(/^[\p{Script=Han}]+$/u);
    }
  });

  it("展开预案时保留自动精选来源与中文策略名", () => {
    route.expanded = true;
    const { html } = card({ ...item, source_tag: "AI精选自动", pattern_label: "r08_weak_to_strong" });
    expect(html).toMatch(/主线分歧弱转强.*AI精选自动/);
    expect(html).not.toMatch(/待核对精选自动|r08_weak_to_strong/);
  });

  it("默认两行摘要，展开才显示仓位、依据、提醒与删除", () => {
    const initial = card();
    expect(initial.html).toMatch(/重点.*样本甲.*600410.*观察.*15%.*13.12.*-0.20%.*aria-expanded="false"/);
    expect(initial.html).toMatch(/低吸 13.05~13.52 · 止损 11.52.*看图.*pool_id=p.*version=v1.*记成交/);
    expect(initial.html).not.toMatch(/制定预案|更新防守|挂载提醒|观察淘汰|删除|30%/);
    initial.toggle();
    const expanded = card();
    expect(expanded.html).toMatch(/情报研判 · 短线主线.*趋势中军.*事件潜伏.*成交量放大.*次日 0.00%/);
    expect(expanded.html).toMatch(/计划仓位.*0%.*5%.*10%.*15%.*20%.*30%.*制定预案.*挂载提醒.*更新防守.*观察淘汰.*删除/);
    expect(expanded.html.match(/记成交/g)).toHaveLength(1);
    expanded.toggle();
    expect(card().html).not.toContain("观察淘汰");
  });

  it("缺失价位不捏造区间，待核对项目不显示个人交易操作", () => {
    expect(card({ ...item, strike_high: null, planned_pct: NaN }).html).toContain("待设价位");
    const pending = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <PendingPoolItem item={{ ...item, plan_status: "AI_PENDING" }} inspect={vi.fn()} />
      </QueryClientProvider>
    );
    expect(pending).toMatch(/待核对.*情报研判 · 短线主线.*看图.*保留观察/);
    expect(pending).not.toMatch(/记成交|short_mainline|WATCHING|挂载提醒/);
  });

  it.each(["radar", "evolution", "auction"] as const)("%s 默认收起，仅非回看核对链接展开", (mode) => {
    function Probe({ history = false }) {
      const layout = usePoolLayout(mode, history);
      return <span>{String(layout.poolCollapsed)}</span>;
    }
    expect(renderToStaticMarkup(<Probe />)).toContain("true");
    route.query = "pool=check";
    expect(renderToStaticMarkup(<Probe />)).toContain("false");
    expect(renderToStaticMarkup(<Probe history />)).toContain("true");
  });
});
