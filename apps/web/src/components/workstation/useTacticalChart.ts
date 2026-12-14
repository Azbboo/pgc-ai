"use client";

import { useMemo } from "react";
import { useQuery, type QueryClient } from "@tanstack/react-query";
import type { Journal, Plan } from "@/components/trade/journal";
import { usePlans } from "@/components/trade/usePlans";
import { request } from "@/lib/httpClient";
import { activePoolItem } from "@/lib/researchPoolLevels";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { chartForStock } from "@/stores/watchScenes";
import type { ResearchPoolItem } from "@/types/screener";
import { selectChartPlan } from "./chartPlanModel";
import { positivePrice, tacticalPoolLevels, type TacticalLevels, type TacticalSpec } from "./tacticalModel";

function planLevels(p: Plan): TacticalLevels {
  const result: TacticalLevels = {};
  for (const k of ["low", "high", "stop", "target"] as const) {
    const value = p[k];
    if (positivePrice(value)) result[k] = value;
  }
  return result;
}

function complete(p: Plan) {
  const { low, high, stop, target } = planLevels(p);
  return !!(low && high && stop && target && stop < low && low <= high && high < target);
}

export function tacticalRecords(
  symbol: string,
  active: string | null,
  expected: string | null,
  plans: Plan[],
  pool?: ResearchPoolItem,
  journal?: Journal,
) {
  const candidates = plans.filter((p) => p.symbol === symbol && p.book?.action !== "archive");
  const selected = selectChartPlan(candidates, symbol, active, true);
  const saved = candidates.find((p) => !p.id.startsWith("pool:") && complete(p));
  const linked =
    selected ?? (expected === null ? (saved ?? candidates.find(complete) ?? candidates[0]) : undefined);
  const expired = expected !== null && (!linked || linked.version !== expected);
  const chosen = expired ? undefined : linked;
  const poolLevels = pool?.symbol.toUpperCase() === symbol ? tacticalPoolLevels(pool) : null;
  const avg =
    journal?.account === "actual"
      ? journal.positions.find((p) => p.symbol === symbol && positivePrice(p.quantity))?.average
      : undefined;
  const cost = positivePrice(avg) ? avg : undefined;
  let source: Omit<TacticalSpec, "livePrice"> | undefined;
  // Never replace an expired version from a price alert with another plan.
  if (!expired) {
    if (chosen && complete(chosen)) {
      const fromPool = chosen.id.startsWith("pool:");
      source = {
        source: fromPool ? "pool" : "plan",
        sourceLabel: fromPool ? "作战池" : "实盘预案",
        levels: { ...planLevels(chosen), cost },
        planId: chosen.id,
      };
    } else if (poolLevels) {
      source = { source: "pool", sourceLabel: "作战池", levels: { ...poolLevels, cost } };
    } else if (cost) {
      source = { source: "position", sourceLabel: "持仓防守", levels: { cost } };
    } else if (chosen && Object.keys(planLevels(chosen)).length) {
      source = { source: "plan", sourceLabel: "实盘预案", levels: planLevels(chosen), planId: chosen.id };
    }
  }
  return { source, linked, expired, chosen, candidates, cost };
}

const journalKey = (owner?: string) => ["trade-journal", owner, "actual"] as const;

export function useTacticalChart(
  symbol: string,
  pool: ResearchPoolItem | undefined,
  daily: boolean,
  aligned: boolean,
  hidden: boolean,
  stockName = symbol,
) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const active = useTerminalStore((s) => s.chartPlan);
  const expected = useTerminalStore((s) => s.chartAlertVersion);
  const muted = useTerminalStore((s) => s.tacticalMutedSymbol === symbol);
  const auto = useTerminalStore((s) => s.tacticalAutoHud) && !muted;
  const member = !!owner && !!token && !hidden;
  const plans = usePlans(false, member);
  const journal = useQuery({
    queryKey: journalKey(owner),
    enabled: member && daily && (auto || !!active),
    queryFn: ({ signal }) => request<Journal>("/user/trades?account=actual", { token, signal }),
    staleTime: 15_000,
    retry: false,
    gcTime: 0,
  });
  const records = useMemo(
    () =>
      tacticalRecords(
        symbol,
        active,
        expected,
        member ? (plans.data ?? []) : [],
        member ? pool : undefined,
        member ? journal.data : undefined,
      ),
    [active, expected, journal.data, member, plans.data, pool, symbol],
  );
  const automatic = member && auto && !!records.source;
  const visible = daily && !hidden && aligned && (active === "draft" || (member && !!active) || automatic);
  const hint = daily && !aligned && automatic;
  return {
    layer: visible
      ? {
          ...records,
          stockName,
          drafting: active === "draft",
          plans,
          journal,
          pool: member ? pool : undefined,
          owner: member ? owner : undefined,
        }
      : undefined,
    hint,
    muted,
  };
}

export type TacticalLayerData = NonNullable<ReturnType<typeof useTacticalChart>["layer"]>;

export function dismissTactical() {
  const desk = useTerminalStore.getState();
  desk.setTacticalMutedSymbol(desk.activeSymbol);
  desk.clearTacticalSeed();
  desk.setChartPlan(null);
  if (desk.showRiskSandbox) desk.setShowRiskSandbox(false);
}

// Both the global key and the toolbar read the same account-scoped records, including auto mode.
export function toggleTactical(client: QueryClient) {
  const desk = useTerminalStore.getState();
  if (desk.hideResearch || desk.hideSymbols || desk.privacyMode || desk.marketMode !== "CN_A") return;
  const { authUser, accessToken } = useAuthStore.getState();
  const owner = authUser?.user_id;
  const symbol = desk.activeSymbol;
  const records =
    owner && accessToken
      ? tacticalRecords(
          symbol,
          desk.chartPlan,
          desk.chartAlertVersion,
          client.getQueryData<Plan[]>(["personal-plans", owner, false, false]) ?? [],
          desk.researchPool.find((p) => p.symbol.toUpperCase() === symbol && activePoolItem(p)),
          client.getQueryData<Journal>(journalKey(owner)),
        )
      : undefined;
  const automatic = desk.tacticalAutoHud && desk.tacticalMutedSymbol !== symbol && records?.source;
  if (
    !desk.pickMode &&
    desk.chartLayoutMode === "single" &&
    desk.watchPanel === "chart" &&
    desk.klinePeriod === "day" &&
    desk.klineAdjustMode === "none" &&
    (desk.chartPlan || automatic)
  ) {
    dismissTactical();
    return;
  }
  if (desk.chartLayoutMode !== "single" || desk.watchPanel !== "chart") {
    useTerminalStore.setState(chartForStock(desk, symbol, "single"));
  }
  desk.setTacticalMutedSymbol(null);
  desk.setKlinePeriod("day");
  desk.setKlineAdjustMode("none");
  desk.setChartPlan(records?.chosen || records?.source?.source === "pool" ? "recent" : "draft");
}
