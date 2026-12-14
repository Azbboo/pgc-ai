"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Award, Search, TrendingUp, X } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import { reviewApi } from "@/lib/reviewApi";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type {
  HoldingsMode,
  HoldingsScope,
  StockHoldingRankItem,
  TraderHoldingRankItem,
} from "@/types/terminal";
import { fmtYiWan, statusMeta } from "./holdingMetrics";
import { HotmoneyHoldingDetails } from "./HotmoneyHoldingDetails";

type HoldingsViewMode = "stocks" | "traders";

interface HotmoneyHoldingsPanelProps {
  onSelectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onAddToPlan: (symbol: string, name: string) => void;
  sopPicks: string[];
}

export function HotmoneyHoldingsPanel({
  onSelectStock,
  onAddToPlan,
  sopPicks,
}: HotmoneyHoldingsPanelProps) {
  const [viewMode, setViewMode] = useState<HoldingsViewMode>("stocks");
  const [days, setDays] = useState<10 | 20 | 30>(20);
  const [scope, setScope] = useState<HoldingsScope>("hotmoney");
  const [mode, setMode] = useState<HoldingsMode>("calibrated");
  const [includeExit, setIncludeExit] = useState(false);
  const [search, setSearch] = useState("");

  const [loading, setLoading] = useState(true);
  const [actualDays, setActualDays] = useState(0);
  const [stockItems, setStockItems] = useState<StockHoldingRankItem[]>([]);
  const [traderItems, setTraderItems] = useState<TraderHoldingRankItem[]>([]);
  const [selectedSymbol, setSelectedSymbol] = useState("");
  const [selectedHolder, setSelectedHolder] = useState("");

  const loadHoldings = useCallback(async () => {
    setLoading(true);
    try {
      const [stRes, trRes] = await Promise.all([
        reviewApi.stockHoldingsRanking({
          days,
          scope,
          mode,
          includeSuspectedExit: includeExit,
          search: search.trim(),
          limit: 60,
        }),
        reviewApi.traderHoldingsRanking({
          days,
          scope,
          mode,
          includeSuspectedExit: includeExit,
          search: search.trim(),
          limit: 60,
        }),
      ]);
      setActualDays(stRes.actual_days || trRes.actual_days || 0);
      setStockItems(stRes.items || []);
      setTraderItems(trRes.items || []);
      setSelectedSymbol((prev) =>
        prev && stRes.items.some((x) => x.symbol === prev)
          ? prev
          : stRes.items[0]?.symbol || ""
      );
      setSelectedHolder((prev) =>
        prev && trRes.items.some((x) => x.holder_key === prev)
          ? prev
          : trRes.items[0]?.holder_key || ""
      );
    } catch {
      setStockItems([]);
      setTraderItems([]);
    } finally {
      setLoading(false);
    }
  }, [days, scope, mode, includeExit, search]);

  useEffect(() => {
    void loadHoldings();
  }, [loadHoldings]);

  const activeStock = useMemo(
    () => stockItems.find((x) => x.symbol === selectedSymbol) ?? stockItems[0] ?? null,
    [stockItems, selectedSymbol]
  );

  const activeTrader = useMemo(
    () => traderItems.find((x) => x.holder_key === selectedHolder) ?? traderItems[0] ?? null,
    [traderItems, selectedHolder]
  );

  const stocksQueue = useMemo<QuickViewQueueContext>(
    () => ({
      title: `近${days}日游资重仓个股榜`,
      items: stockItems.map((s) => ({
        symbol: s.symbol,
        name: s.stock_name,
        tag: `估算 ${fmtYiWan(s.est_holding_yi)}`,
      })),
    }),
    [stockItems, days]
  );

  const traderPositionsQueue = useMemo<QuickViewQueueContext>(
    () => ({
      title: activeTrader ? `${activeTrader.holder_name} 估算持仓股` : "游资持仓股",
      items: (activeTrader?.positions ?? []).map((p) => ({
        symbol: p.symbol,
        name: p.stock_name,
        tag: `估算 ${fmtYiWan(p.est_holding_yi)}`,
      })),
    }),
    [activeTrader]
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2.5 overflow-hidden p-3 text-xs">
      {/* Compact Filter Toolbar */}
      <div className="panel-card rounded-[var(--desk-round)] flex shrink-0 flex-wrap items-center justify-between gap-2 px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center rounded-[5px] border border-hairline bg-subtle p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setViewMode("stocks")}
              className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-bold transition-colors ${
                viewMode === "stocks" ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              <TrendingUp className="h-3.5 w-3.5" />
              个股游资持仓榜 ({stockItems.length})
            </button>
            <button
              type="button"
              onClick={() => setViewMode("traders")}
              className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-bold transition-colors ${
                viewMode === "traders" ? "bg-panel text-gold shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              <Award className="h-3.5 w-3.5" />
              游资持仓组合 ({traderItems.length})
            </button>
          </div>

          <div className="flex items-center rounded border border-hairline bg-subtle p-0.5 text-[10.5px]">
            {([10, 20, 30] as const).map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDays(d)}
                className={`rounded px-2 py-0.5 font-semibold ${
                  days === d ? "bg-panel text-optic" : "text-ink2 hover:text-ink1"
                }`}
              >
                {d}日
              </button>
            ))}
          </div>

          <div className="flex items-center rounded border border-hairline bg-subtle p-0.5 text-[10.5px]">
            <button
              type="button"
              onClick={() => setMode("calibrated")}
              className={`rounded px-2 py-0.5 font-semibold ${
                mode === "calibrated" ? "bg-panel text-gold" : "text-ink2 hover:text-ink1"
              }`}
              title="按建仓日后每日真实收盘涨跌幅动态校准现值与浮盈亏"
            >
              估算现值
            </button>
            <button
              type="button"
              onClick={() => setMode("raw_net")}
              className={`rounded px-2 py-0.5 font-semibold ${
                mode === "raw_net" ? "bg-panel text-gold" : "text-ink2 hover:text-ink1"
              }`}
              title="严格按窗口内龙虎榜累计买入减卖出净额汇总"
            >
              纯窗口净额
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex items-center rounded-[5px] border border-hairline bg-subtle p-0.5 text-[10.5px]">
            {(
              [
                ["hotmoney", "高可信游资"],
                ["hotmoney_inst", "游资+机构"],
                ["all_active", "全部活跃席位"],
              ] as Array<[HoldingsScope, string]>
            ).map(([k, lb]) => (
              <button
                key={k}
                type="button"
                onClick={() => setScope(k)}
                className={`rounded px-2 py-0.5 font-semibold transition-colors ${
                  scope === k ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                {lb}
              </button>
            ))}
          </div>

          <label className="flex cursor-pointer items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] text-ink1">
            <input
              type="checkbox"
              checked={includeExit}
              onChange={(e) => setIncludeExit(e.target.checked)}
              className="accent-optic"
            />
            含疑似离场
          </label>

          <div className="relative w-44">
            <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-ink2" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜股票 / 代码 / 游资"
              className="w-full rounded border border-hairline bg-subtle py-1 pl-7 pr-6 text-[11px] text-ink1 outline-none focus:border-optic"
            />
            {search && (
              <button
                type="button"
                onClick={() => setSearch("")}
                aria-label="清空搜索"
                className="absolute right-1.5 top-1.5 text-ink2 hover:text-ink1"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Master-Detail Ranking Split */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 overflow-hidden lg:grid-cols-12">
        {/* Left 5 Cols: Ranking List */}
        <section className="panel-card rounded-[var(--desk-round)] flex min-h-0 flex-col gap-2 p-3 lg:col-span-5">
          <div className="flex shrink-0 items-center justify-between border-b border-hairline pb-2 text-[11px]">
            <span className="font-bold text-ink1">
              {viewMode === "stocks" ? "个股游资净持仓排名" : "游资活跃持仓市值榜"}
            </span>
            <span className="font-mono-num text-ink2">实盘龙虎榜样本 {actualDays} 日</span>
          </div>

          <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-1">
            {loading ? (
              <div className="py-12 text-center text-ink2">正在回算近 {days} 日龙虎榜游资持仓...</div>
            ) : viewMode === "stocks" ? (
              stockItems.length === 0 ? (
                <div className="py-12 text-center text-ink2">
                  当前筛选下暂无符合持仓条件的标的（可勾选「含疑似离场」或扩大统计范围）
                </div>
              ) : (
                stockItems.map((it, idx) => {
                  const active = activeStock?.symbol === it.symbol;
                  const sm = statusMeta(it.overall_status);
                  return (
                    <button
                      key={it.symbol}
                      type="button"
                      onClick={() => setSelectedSymbol(it.symbol)}
                      className={`w-full rounded-[var(--desk-round)] border p-2.5 text-left transition-colors ${
                        active
                          ? "border-optic/70 bg-optic/10 shadow-sm"
                          : "border-hairline bg-subtle/40 hover:border-optic/40 hover:bg-subtle/80"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span className="font-mono-num inline-flex h-5 w-5 shrink-0 items-center justify-center rounded bg-panel text-[10px] font-bold text-ink1">
                            {idx + 1}
                          </span>
                          <span className="truncate text-[13px] font-bold text-ink1">
                            {it.stock_name}
                          </span>
                          <span className="font-mono-num shrink-0 text-[10.5px] text-ink2">
                            {it.symbol.split(".")[0]}
                          </span>
                          <span className={`shrink-0 rounded border px-1 py-0.5 text-[9px] font-bold ${sm.cls}`}>
                            {it.overall_status_label}
                          </span>
                        </div>
                        <span className="font-mono-num shrink-0 text-xs font-extrabold text-up">
                          {fmtYiWan(it.est_holding_yi)}
                        </span>
                      </div>

                      <div className="font-mono-num mt-1.5 flex items-center justify-between gap-2 text-[10.5px] text-ink2">
                        <span>
                          在场 <b className="text-ink1">{it.holder_count}</b> 路 · 浮盈{" "}
                          <b className={it.weighted_unrealized_pct >= 0 ? "text-up" : "text-down"}>
                            {fmtPct(it.weighted_unrealized_pct)}
                          </b>
                        </span>
                        <span className="truncate font-sans text-[10px] text-ink2">
                          {it.holders
                            .slice(0, 3)
                            .map((h) => h.holder_name)
                            .join("、")}
                        </span>
                      </div>
                    </button>
                  );
                })
              )
            ) : traderItems.length === 0 ? (
              <div className="py-12 text-center text-ink2">当前筛选下暂无在场游资组合</div>
            ) : (
              traderItems.map((tr, idx) => {
                const active = activeTrader?.holder_key === tr.holder_key;
                return (
                  <button
                    key={tr.holder_key}
                    type="button"
                    onClick={() => setSelectedHolder(tr.holder_key)}
                    className={`w-full rounded-[var(--desk-round)] border p-2.5 text-left transition-colors ${
                      active
                        ? "border-gold/70 bg-gold/10 shadow-sm"
                        : "border-hairline bg-subtle/40 hover:border-gold/40 hover:bg-subtle/80"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-1.5">
                        <span className="font-mono-num inline-flex h-5 w-5 shrink-0 items-center justify-center rounded bg-panel text-[10px] font-bold text-ink1">
                          {idx + 1}
                        </span>
                        <span className="rounded border border-gold/40 bg-gold/15 px-1 py-0.5 text-[9px] font-bold text-gold">
                          {tr.tier}级
                        </span>
                        <span className="truncate text-[13px] font-bold text-ink1">
                          {tr.holder_name}
                        </span>
                      </div>
                      <span className="font-mono-num shrink-0 text-xs font-extrabold text-up">
                        {fmtYiWan(tr.est_holding_yi)}
                      </span>
                    </div>

                    <div className="font-mono-num mt-1.5 flex items-center justify-between gap-2 text-[10.5px] text-ink2">
                      <span>
                        持仓 <b className="text-ink1">{tr.stock_count}</b> 股 · 组合盈亏{" "}
                        <b className={tr.weighted_unrealized_pct >= 0 ? "text-up" : "text-down"}>
                          {fmtPct(tr.weighted_unrealized_pct)}
                        </b>
                      </span>
                      <span className="truncate font-sans text-[10px] text-ink2">
                        {tr.positions
                          .slice(0, 3)
                          .map((p) => p.stock_name)
                          .join("、")}
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </div>

          <div className="shrink-0 border-t border-hairline/70 pt-1.5 text-[10px] text-ink2">
            提示：基于龙虎榜公开买卖流水与后续收盘价推算，未上榜日隐蔽出货将按换手与时间标为「疑似已离场」。
          </div>
        </section>

        {/* Right 7 Cols: Detailed Holdings Breakdown */}
        <HotmoneyHoldingDetails
          viewMode={viewMode}
          activeStock={activeStock}
          activeTrader={activeTrader}
          stocksQueue={stocksQueue}
          traderPositionsQueue={traderPositionsQueue}
          onSelectStock={onSelectStock}
          onAddToPlan={onAddToPlan}
          sopPicks={sopPicks}
        />
      </div>
    </div>
  );
}
