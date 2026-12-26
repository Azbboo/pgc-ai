"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { validTicker } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { buildAnchorTactical } from "./tacticalModel";

// Rankings may be stale. Resolve one unadjusted quote only on explicit launch.
async function verifiedDraft(symbol: string, day: string) {
  if (!day || !validTicker(symbol, "CN_A")) return null;
  const data = await api.kline(symbol, "day", "6m", { adjust: "none" });
  if (
    data.symbol !== symbol || data.period !== "day" || data.adj_applied || data.data_origin === "unavailable" ||
    (data.adjust_mode && data.adjust_mode !== "none") || data.stale_reason ||
    (data.latest_trade_date ?? data.bars.at(-1)?.iso) !== day
  ) return null;
  return buildAnchorTactical(data.quote.price);
}

export function useRankingTactical(day: string, historical: boolean, view: "review" | "echelon", sourceLabel?: string) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const mode = useTerminalStore((s) => view === "echelon" ? s.echelonMode : null);
  const [pendingSymbol, setPending] = useState<string>();
  const request = useRef<symbol | null>(null);
  useEffect(() => {
    setPending(undefined);
    return () => { request.current = null; };
  }, [day, historical, hidden, mode, view, sourceLabel]);

  const launch = async (symbol: string) => {
    const id = Symbol(symbol);
    request.current = id;
    setPending(symbol);
    const levels = await verifiedDraft(symbol, day).catch(() => null);
    if (id !== request.current) return;
    setPending(undefined);
    const state = useTerminalStore.getState();
    const expectedView = view === "echelon" ? "theme" : view;
    if (
      state.privacyMode || state.hideSymbols || state.hideResearch ||
      state.activeView !== expectedView || state.rollingDays[state.dayIdx]?.iso !== day ||
      state.rollingDays.at(-1)?.iso !== day || (view === "echelon" && state.echelonMode !== mode)
    ) return;
    if (!levels) {
      state.pushToast({ title: "暂时无法核对当日价格，请稍后重试", tone: "warn" });
      return;
    }
    state.openTacticalSeed({
      symbol, sourceLabel: sourceLabel ?? (view === "review" ? "龙虎榜推演" : "梯队推演"), ...levels, navigate: true,
    });
  };

  return { pendingSymbol, onTactical: hidden || historical || !day ? undefined : launch };
}
