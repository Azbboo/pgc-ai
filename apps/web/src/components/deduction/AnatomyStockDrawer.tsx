"use client";

import { Check, Info, Layers, Plus, ShieldCheck, TrendingUp } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { AnatomyPartItem, AnatomyStockItem } from "@/types/terminal";
import { safeNum, stageAccent } from "./DiffusionCards";

interface AnatomyStockDrawerProps {
  part: AnatomyPartItem | null;
  trackName: string;
  disclaimer: string;
  sopPicks: string[];
  onSelectStock: (symbol: string, queueItems?: { symbol: string; name: string; tag?: string }[]) => void;
  onAddToPlan: (symbol: string, name: string) => void;
}

function stockRoleClass(roleType: AnatomyStockItem["role_type"]): string {
  if (roleType === "PENDING") return "border-transparent bg-subtle text-ink2";
  if (roleType === "ANCHOR") return "border-up/45 bg-up/15 text-up";
  if (roleType === "CATCHUP") return "border-gold/50 bg-gold/15 text-gold";
  if (roleType === "HIGH") return "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn";
  return "border-optic/45 bg-optic/15 text-optic";
}

function accentPinBg(accent: string): string {
  if (accent === "emerald") return "bg-emerald-700 text-white";
  if (accent === "gold") return "bg-gold text-[var(--gold-ink)]";
  if (accent === "up") return "bg-rose-600 text-white";
  if (accent === "purple") return "bg-purpleWarn text-[var(--control-ink)]";
  return "bg-optic text-[var(--control-ink)]";
}

/** Right-side 5-day verified stock drawer synced to the selected hardware anatomy part (`01`~`06`). */
export function AnatomyStockDrawer({
  part,
  trackName,
  disclaimer,
  sopPicks,
  onSelectStock,
  onAddToPlan,
}: AnatomyStockDrawerProps) {
  if (!part) {
    return (
      <div className="panel-card flex h-full min-h-[300px] items-center justify-center rounded-[var(--desk-round)] p-6 text-xs text-ink2">
        点击左侧任意编号部位查看成本占比与 区间涨幅
      </div>
    );
  }

  const st = stageAccent(part.stage_key);
  const lag5 = part.lag_vs_track_5d;
  const queueItems = part.stocks.map((s) => ({
    symbol: s.symbol,
    name: s.name,
    tag: `${part.name} · ${s.role}`,
  }));

  return (
    <div className="flex min-h-0 min-w-0 flex-col overflow-hidden rounded-[var(--desk-round)] bg-panel">
      {/* Header: Part Code + Title + Cost Range + Stage */}
      <div className="shrink-0 px-3 pt-3">
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <span
              className={`font-mono-num flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[11px] font-extrabold shadow-sm ${accentPinBg(
                part.accent
              )}`}
            >
              {part.code}
            </span>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <h4 className="truncate text-[13.5px] font-extrabold text-ink1">{part.name}</h4>
                <span className="shrink-0 rounded bg-subtle px-1.5 py-0.5 text-[9.5px] font-semibold text-ink2">
                  {part.tier_label}
                </span>
              </div>
              <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10px] text-ink2">
                <span className="font-mono-num font-semibold text-gold">
                  价值量约 {part.cost_range_label}
                </span>
                <span>·</span>
                <span className="truncate">{part.barrier_tag}</span>
              </div>
            </div>
          </div>

          <span className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-bold ${st.pill}`}>
            {part.stage_label}
          </span>
        </div>

        {/* 4 Compact Real-Time Metrics */}
        <div className="font-mono-num mt-2.5 grid grid-cols-4 gap-1.5 text-center">
          <div className="rounded-lg bg-subtle/70 px-1 py-2">
            <div className="text-[9.5px] text-ink2">当日均值</div>
            <div
              className={`mt-0.5 text-[12px] font-extrabold ${
                part.pct_chg == null || part.pct_chg === 0 ? "text-ink2" : part.pct_chg > 0 ? "text-up" : "text-down"
              }`}
            >
              {fmtPct(part.pct_chg)}
            </div>
          </div>
          <div className="rounded-lg bg-subtle/70 px-1 py-2">
            <div className="text-[9.5px] text-ink2">近 5 日</div>
            <div
              className={`mt-0.5 text-[12px] font-bold ${
                part.cum_5d_pct == null || part.cum_5d_pct === 0 ? "text-ink2" : part.cum_5d_pct > 0 ? "text-up" : "text-down"
              }`}
            >
              {fmtPct(part.cum_5d_pct)}
            </div>
          </div>
          <div className="rounded-lg bg-subtle/70 px-1 py-2">
            <div className="text-[9.5px] text-ink2">差距 · 百分点</div>
            <div
              className={`mt-0.5 text-[11.5px] font-bold ${
                lag5 == null ? "text-ink2" : lag5 >= 1.5 ? "text-optic" : lag5 <= -1.5 ? "text-up" : "text-ink1"
              }`}
            >
              {lag5 == null ? "—" : lag5 > 0 ? (-lag5).toFixed(1) : lag5 < 0 ? "+" + Math.abs(lag5).toFixed(1) : "0.0"}
            </div>
          </div>
          <div className="rounded-lg bg-subtle/70 px-1 py-2">
            <div className="text-[9.5px] text-ink2">近 20 日</div>
            <div
              className={`mt-0.5 text-[12px] font-bold ${
                part.cum_20d_pct == null || part.cum_20d_pct === 0 ? "text-ink2" : part.cum_20d_pct > 0 ? "text-up" : "text-down"
              }`}
            >
              {fmtPct(part.cum_20d_pct)}
            </div>
          </div>
        </div>

        <p className="mt-2 text-[10.5px] leading-relaxed text-ink2">{part.description}</p>
      </div>

      {/* Sub-header */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-1 px-3 pt-3 pb-1 text-[10.5px]">
        <span className="flex items-center gap-1 font-bold text-ink1">
          <ShieldCheck className="h-3.5 w-3.5 text-optic" />
          成分 {part.stock_count}/{part.universe_count} · 5日 {part.sample_5d} · 20日 {part.sample_20d}
        </span>
        <span className="font-mono-num text-[10px] text-ink2">
          上涨 <b className="text-up">{part.up_count}</b>/{part.stock_count} · 成交{" "}
          <b className="text-ink1">{part.total_amount_yi == null ? "—" : part.total_amount_yi.toFixed(0) + "亿"}</b>
          {part.zt_count > 0 && (
            <>
              {" "}
              · <b className="text-gold">{part.zt_count}涨停</b>
            </>
          )}
        </span>
      </div>

      {/* Verified Stock List */}
      <div className="min-h-0 flex-1 space-y-1 overflow-y-auto px-1.5 py-1">
        {part.stocks.length === 0 ? (
          <div className="flex h-32 flex-col items-center justify-center gap-1 text-[11px] text-ink2">
            <Layers className="h-4 w-4 opacity-60" />
            <span>当前日期暂无「{trackName} · {part.name}」成分快照</span>
          </div>
        ) : (
          part.stocks.map((stk) => {
            const inPlan = sopPicks.includes(stk.symbol);
            return (
              <div
                key={stk.symbol}
                className="group relative rounded-[var(--desk-round)] px-2 py-2 transition-colors odd:bg-subtle/30 hover:bg-subtle/90 focus-within:bg-subtle/70"
              >
                <button type="button" className="absolute inset-0 rounded-[var(--desk-round)] focus-visible:ring-2 focus-visible:ring-optic"
                  data-preview-symbol={stk.symbol} data-stock-name={stk.name}
                  onClick={() => onSelectStock(stk.symbol, queueItems)}
                  aria-label={"查看" + stk.name + "行情"} />
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span
                      className={`shrink-0 rounded border px-1.5 py-0.5 text-[9.5px] font-bold ${stockRoleClass(
                        stk.role_type
                      )}`}
                    >
                      {stk.role}
                    </span>
                    <span className="truncate text-[12px] font-bold text-ink1 hover:text-optic">
                      {stk.name}
                    </span>
                    <span className="font-mono-num shrink-0 text-[10px] text-ink2">{stk.code}</span>
                    {stk.boards >= 1 && (
                      <span className="font-mono-num shrink-0 rounded bg-up/15 px-1 py-0.5 text-[9.5px] font-bold text-up">
                        {stk.boards}板
                      </span>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onAddToPlan(stk.symbol, stk.name);
                    }}
                    disabled={inPlan}
                    aria-label={stk.name + (inPlan ? "已加入计划" : "加入计划")}
                    className={`relative flex shrink-0 items-center gap-0.5 rounded-lg px-2 py-1 text-[10px] font-semibold transition-colors ${
                      inPlan
                        ? "border-gold/50 bg-gold/15 text-gold"
                        : "border-optic/40 bg-optic/10 text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                    }`}
                  >
                    {inPlan ? <Check className="h-3 w-3" /> : <Plus className="h-3 w-3" />}
                    {inPlan ? "已加入" : "计划"}
                  </button>
                </div>

                <div className="font-mono-num mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[10.5px]">
                  <span
                    className={safeNum(stk.pct_chg) >= 0 ? "font-bold text-up" : "font-bold text-down"}
                  >
                    当日 {fmtPct(stk.pct_chg)}
                  </span>
                  <span
                    className={
                      stk.role_type === "HIGH"
                        ? "font-semibold text-purpleWarn"
                        : stk.role_type !== "ANCHOR" && stk.cum_5d_pct != null && stk.cum_5d_pct <= 8
                        ? "font-semibold text-optic"
                        : "text-ink1"
                    }
                  >
                    5日 {fmtPct(stk.cum_5d_pct)}
                  </span>
                  <span className={safeNum(stk.vol_mult_5d) >= 1.3 ? "font-semibold text-gold" : "text-ink2"}>
                    {stk.vol_mult_5d != null ? "较五日均量 " + stk.vol_mult_5d.toFixed(1) + " 倍" : stk.vol_mult_1d != null ? "较昨日 " + stk.vol_mult_1d.toFixed(1) + " 倍" : "量比 —"}
                  </span>
                  <span className="text-ink2">距5日线 {fmtPct(stk.ma5_dev_pct)}</span>
                  <span className="text-ink2">额 {stk.amount_yi == null ? "—" : stk.amount_yi.toFixed(1) + "亿"}</span>
                </div>

                <div title={stk.reason} className="mt-1 flex items-start gap-1 text-[10.5px] leading-relaxed text-ink2">
                  <TrendingUp className="mt-0.5 h-2.5 w-2.5 shrink-0 opacity-70" />
                  <span>{stk.reason}</span>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Transparent Disclaimer Footer */}
      <div className="flex shrink-0 items-center gap-1.5 px-3 py-1.5 text-[9.5px] text-ink2">
        <Info className="h-3 w-3 shrink-0 opacity-75" />
        <details className="min-w-0"><summary className="cursor-pointer">样本与估算说明</summary><p className="pt-1 leading-relaxed">{disclaimer}</p></details>
      </div>
    </div>
  );
}
