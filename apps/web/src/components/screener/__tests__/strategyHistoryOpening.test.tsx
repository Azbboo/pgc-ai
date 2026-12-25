import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { StrategyHistoryItem } from "@/types/terminal";
import { StrategyHistoryTable } from "../StrategyHistoryTable";

beforeEach(() => { vi.stubGlobal("React", React); });
afterEach(() => { vi.unstubAllGlobals(); });

const signal: StrategyHistoryItem = {
  version_id: "hotmoney_resonance@v2.0", strategy_id: "hotmoney_resonance", strategy_name: "真席游资共振", trade_date: "2026-12-18",
  symbol: "600001.SH", code: "600001", name: "样本股份", industry: "银行", rank_idx: 1, score: 76, grade: "A",
  entry_close: 0, entry_mode: "NEXT_OPEN", outcome_status: "PENDING", pct_chg: 1, amount_yi: 6,
  emotion_stage: "start", emotion_label: "启动", emotion_temp: 51, sector_zt_count: 2,
  reason_brief: "榜单公布后等开盘", next_trade_date: null, next_open_pct: null, next_high_pct: null,
  next_close_pct: null, t3_max_pct: null, t3_close_pct: null, t5_max_pct: null, t5_close_pct: null,
  is_big_noodle: false,
};

function render(row: StrategyHistoryItem) {
  return renderToStaticMarkup(
    <StrategyHistoryTable
      history={[row]} perf={null} focusedStrategy="ALL" stageFilter="ALL" outcomeFilter="ALL"
      onChangeOutcomeFilter={vi.fn()} onClearStageFilter={vi.fn()} onClearAllFilters={vi.fn()}
      onSelectStock={vi.fn()} onContextMenu={vi.fn()}
    />
  );
}

it("keeps the opening status separate from returns on unfilled orders", () => {
  const pending = render(signal);
  const locked = render({ ...signal, outcome_status: "UNBUYABLE" });
  expect(pending).toContain("待开盘");
  expect(locked).toContain("一字涨停未成交");
  for (const html of [pending, locked]) {
    expect(html).toContain("次日开盘买点");
    expect(html).not.toMatch(/待次日|NEXT_OPEN|UNBUYABLE|NaN|undefined/);
  }
});

it("labels every return on a narrow history row and keeps the actual opening price", () => {
  const html = render({ ...signal, entry_close: 12.35, t0_o2c_pct: 1.5, next_close_pct: 2.35 });
  expect(html).toContain('data-label="买日溢价"');
  expect(html).toContain('data-label="次日收盘"');
  expect(html).toContain("12.35");
  expect(html).toContain("2.35%");
  expect(html).not.toContain("待开盘");
});

it("separates the locked observation from the actual net sale on resumption", () => {
  const waiting = render({ ...signal, entry_close: 10.2, next_close_pct: -7.35 });
  expect(waiting).toContain("待平仓");
  expect(waiting).not.toContain("平仓胜率");
  const sold = render({ ...signal, entry_close: 10.2, next_close_pct: -7.35, is_big_noodle: true, outcome_status: "COMPLETE",
    exit_trade_date: "2026-12-23", split_trail_ret_pct: -2.25, primary_pct: -2.25 });
  expect(sold).toContain("平仓胜率");
  expect(sold).toContain("2026-12-23");
  expect(sold).toContain("-2.25%");
  expect(sold).toContain("平仓盈利");
  expect(sold).not.toMatch(/次日兑现|待次日|待平仓|大面|次日收红/);
});
