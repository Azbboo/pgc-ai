"use client";

import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { useRankingTactical } from "@/components/workstation/useRankingTactical";
import { updateStockList, useTodayPlanSymbols } from "@/lib/stockLists";
import { validTicker } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { BriefingStock, HotmoneyReviewPayload } from "@/types/review";
import { evaluateReviewRisk, reviewHidden, type RiskGuardState } from "../reviewGuards";
import css from "./Briefing.module.css";

export function useBriefingActions(
  data: HotmoneyReviewPayload,
  historical: boolean,
  onSelect: (symbol: string) => void,
  opts?: {
    selectedDay?: string;
    changing?: boolean;
    loading?: boolean;
    error?: boolean;
    riskState?: RiskGuardState;
  }
) {
  const cache = useQueryClient();
  const selected = useTodayPlanSymbols();
  const hidden = useTerminalStore(reviewHidden);
  const risk =
    opts?.riskState ??
    evaluateReviewRisk(data, {
      selectedDay: opts?.selectedDay ?? data.trade_date,
      changing: opts?.changing ?? false,
      loading: opts?.loading,
      error: opts?.error,
    });
  const avoid = risk.hardBlocked;
  const softWarnings = risk.softWarnings;
  const riskReady = risk.ready;
  const riskReason = risk.reason;
  const tactical = useRankingTactical(data.trade_date, historical || !riskReady, "review", "复盘推演");
  const add = (stock: BriefingStock) => {
    if (!riskReady || hidden || reviewHidden() || avoid.has(stock.symbol.toUpperCase())) return;
    return updateStockList("plan", stock.symbol, stock.name, cache, false, "复盘简报");
  };
  return { selected, tactical, onSelect, hidden, avoid, softWarnings, riskReady, riskReason, add };
}

export type BriefingActions = Omit<
  ReturnType<typeof useBriefingActions>,
  "softWarnings" | "riskReady" | "riskReason"
> & {
  softWarnings?: ReadonlySet<string>;
  riskReady?: boolean;
  riskReason?: string;
};
type Props = { stock: BriefingStock; actions: BriefingActions };

export function metric(n: number | null, unit = " 亿", signed = true) {
  return n == null || !Number.isFinite(n) ? "—" : (signed && n > 0 ? "+" : "") + n.toFixed(2) + unit;
}

export function direction(value: number | null) {
  return !value || !Number.isFinite(value) ? "text-ink2" : value > 0 ? "text-up" : "text-down";
}

export function StockName({ stock, actions }: Props) {
  return (
    <button type="button" className={css.name} data-preview-symbol={stock.symbol} data-stock-name={stock.name}
      onClick={() => actions.onSelect(stock.symbol)}>{stock.name}</button>
  );
}

export function BriefingStockActions({ stock, actions, tactical = false, avoid = false }: Props & {
  tactical?: boolean; avoid?: boolean;
}) {
  const { symbol } = stock;
  const { onTactical, pendingSymbol } = actions.tactical;
  const riskReady = actions.riskReady !== false;
  const allowed =
    riskReady && !avoid && !actions.hidden && !actions.avoid.has(symbol.toUpperCase()) && validTicker(symbol, "CN_A");
  return (
    <div className={css.actions}>
      <button type="button" onClick={() => actions.onSelect(symbol)}>看详情</button>
      {allowed && tactical && onTactical && (
        <button type="button" disabled={pendingSymbol === symbol} onClick={() => !reviewHidden() && onTactical(symbol)}>
          {pendingSymbol === symbol ? "核对中…" : "推演"}
        </button>
      )}
      {allowed && (actions.selected.has(symbol)
        ? <Link href={"/trade?tab=plan&symbol=" + encodeURIComponent(symbol)}>已在预案</Link>
        : <button type="button" className={css.add} onClick={() => actions.add(stock)}>+ 今日预案</button>)}
    </div>
  );
}
