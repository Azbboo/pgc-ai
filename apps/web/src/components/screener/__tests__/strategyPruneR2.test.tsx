import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { readScreen } from "@/components/theme/discoveryRoute";
import { api } from "@/lib/api";
import { prefetchRouteData } from "@/lib/routePrefetch";
import { arenaQuery, evolutionHistoryQuery, performanceQuery } from "@/lib/screenerQueries";
import type { StrategyId } from "@/types/terminal";
import { StrategyEvolutionPanel } from "../StrategyEvolutionPanel";

const retired: StrategyId[] = [
  "auction_hunter", "sector_resonance_trend", "mainline_leader_dip", "breakout_pullback_vcp",
  "first_board_pullback", "weak_to_strong", "hotmoney_resonance", "r09_anti_nuke",
  "r03_leader_relay", "broken_board_rebound", "chan_structure_buy",
];
const day = "2026-12-21";
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

it.each(retired)("preserves the dated evolution ledger and radar for %s", async (scene) => {
  vi.stubGlobal("React", React);
  const client = new QueryClient();
  const params = new URLSearchParams({ mode: "evolution", day, scene });
  const config = readScreen(params, false);
  expect(config.selectionId).toBe(scene);
  const focus = config.selectionId === "opportunities" || config.selectionId === "resonance"
    ? null : config.selectionId;
  renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <StrategyEvolutionPanel initialFocusStrategy={focus} asOf={config.day} />
    </QueryClientProvider>
  );
  const history = evolutionHistoryQuery(45, scene, "ALL", "ALL", day);
  expect(client.getQueryState(history.queryKey)).toBeDefined();
  const load = vi.spyOn(api, "strategyHistory").mockResolvedValue({ items: [], total: 0 });
  await client.fetchQuery(history);
  expect(load).toHaveBeenCalledWith(expect.objectContaining({ strategy_id: scene, as_of: day }));

  const prefetch = vi.spyOn(client, "prefetchQuery").mockResolvedValue(undefined);
  prefetchRouteData(client, "/screener?" + params);
  const keys = prefetch.mock.calls.map(([opts]) => opts.queryKey);
  expect(keys).toContainEqual(history.queryKey);
  expect(keys).toContainEqual(performanceQuery(45, day).queryKey);
  expect(keys).toContainEqual(arenaQuery(scene, null, day, "").queryKey);
  params.set("mode", "radar");
  expect(readScreen(params, false).selectionId).toBe(scene);
  params.delete("day");
  expect(readScreen(params, false).selectionId).toBe("r08_weak_to_strong");
  client.clear();
});
