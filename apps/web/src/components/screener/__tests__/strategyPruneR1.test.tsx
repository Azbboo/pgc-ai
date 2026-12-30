import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { StrategyHistoryTable } from "../StrategyHistoryTable";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { readScreen } from "@/components/theme/discoveryRoute";
import { api } from "@/lib/api";
import { arenaQuery, auctionFilters } from "@/lib/screenerQueries";
import type { StrategyArenaPayload, StrategyHistoryItem, StrategyId } from "@/types/terminal";

const retired: StrategyId[] = [
  "auction_hunter", "sector_resonance_trend", "mainline_leader_dip", "breakout_pullback_vcp",
  "first_board_pullback", "weak_to_strong", "hotmoney_resonance", "r09_anti_nuke",
  "r03_leader_relay", "broken_board_rebound", "chan_structure_buy",
];

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it("normalizes retired live bookmarks before prefetch while preserving dated scenes and independent auctions", async () => {
  const day = "2026-12-21";
  const load = vi.spyOn(api, "strategyArena").mockImplementation(async (sid, date) => ({
    selected_strategy: { strategy_id: date ? sid : "r08_weak_to_strong" }, trade_date: date ?? "2026-12-22",
  }) as StrategyArenaPayload);
  const client = new QueryClient();
  for (const scene of retired) {
    for (const date of ["", day]) {
      const target = date ? scene : "r08_weak_to_strong";
      const params = new URLSearchParams({ mode: "radar", scene, day: date });
      const config = readScreen(params, false);
      expect(config.selectionId).toBe(target);
      const result = await client.fetchQuery(arenaQuery(config.selectionId, null, date, "", true));
      expect(result.selected_strategy.strategy_id).toBe(target);
      expect(load).toHaveBeenLastCalledWith(target, date || undefined, expect.any(Object));
    }
  }
  for (const scene of ["auction_hunter", "r03_leader_relay", "r09_anti_nuke"]) {
    expect(auctionFilters(new URLSearchParams(`auctionScene=${scene}`)).strategyFilter).toBe("all");
  }
  expect(auctionFilters(new URLSearchParams("auctionScene=r08_weak_to_strong")).strategyFilter).toBe("r08_weak_to_strong");
  for (const scene of ["first_board", "inst_vcp_breakout", "vol_breakout", "resonance", "opportunities"]) {
    expect(readScreen(new URLSearchParams({ scene }), false).selectionId).toBe(scene);
  }
  client.clear();
});

it("keeps same-day fills from distinct official versions as separate keyed rows", () => {
  const keys: string[] = [];
  const create = React.createElement;
  vi.stubGlobal("React", {
    ...React,
    createElement: (type: string, props: Record<string, string>, ...children: React.ReactNode[]) => {
      if (type === "tr" && props?.["data-preview-symbol"]) keys.push(props.key);
      return create(type, props, ...children);
    },
  });
  const history = ["v1", "v2"].map(tag => ({
    version_id: "auction_hunter@" + tag, strategy_id: "auction_hunter", strategy_name: "竞价猎手",
    trade_date: "2026-12-21", symbol: "600001.SH", name: "样本", entry_close: 10, grade: "A",
    score: 80, amount_yi: 3, pct_chg: 1, outcome_status: "COMPLETE", primary_pct: 5,
  } as StrategyHistoryItem));
  renderToStaticMarkup(
    <StrategyHistoryTable
      history={history} perf={null} focusedStrategy="ALL" stageFilter="ALL" outcomeFilter="ALL"
      onChangeOutcomeFilter={vi.fn()} onClearStageFilter={vi.fn()} onClearAllFilters={vi.fn()}
      onSelectStock={vi.fn()} onContextMenu={vi.fn()}
    />
  );
  expect(new Set(keys).size).toBe(2);
  history.forEach((row, i) => expect(keys[i]).toContain(row.version_id));
});
