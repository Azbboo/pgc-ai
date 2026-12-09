"use client";

import { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, Plus, ShieldCheck } from "lucide-react";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { AuctionCandidateItem, AuctionStrategyFilter } from "@/types/callAuction";

const STRATEGY_PILLS: Array<{ key: AuctionStrategyFilter; label: string }> = [
  { key: "all", label: "全部精选" },
  { key: "r08_weak_to_strong", label: "主线分歧弱转强" },
  { key: "auction_hunter", label: "竞价猎手抢筹" },
  { key: "r03_leader_relay", label: "主线龙头温和接力" },
  { key: "r09_anti_nuke", label: "断板低开防核反抽" },
];

const SEAL_LABELS: Record<string, { label: string; cls: string }> = {
  new_seal: { label: "新封涨停", cls: "bg-up/15 text-up" },
  add: { label: "加单封强", cls: "bg-up/15 text-up" },
  expanded: { label: "封单递增", cls: "bg-up/15 text-up" },
  stable: { label: "封单稳固", cls: "bg-gold/15 text-gold" },
  reduce: { label: "撤单缩水", cls: "bg-purpleWarn/15 text-purpleWarn" },
  shrunk: { label: "封单缩水", cls: "bg-purpleWarn/15 text-purpleWarn" },
  gone: { label: "最后撤单", cls: "bg-down/15 text-down" },
  none: { label: "常规竞价", cls: "bg-subtle text-ink2" },
};

function verdictBadge(tier: string): { label: string; cls: string } {
  if (tier === "CORE_MEAT" || tier === "S_PICK") return { label: "核心抢筹", cls: "border-up/50 bg-up/15 text-up" };
  if (tier === "A_PICK") return { label: "A级精选", cls: "border-gold/50 bg-gold/15 text-gold" };
  if (tier === "LOCKED_LIMIT") return { label: "一字封死", cls: "border-gold/40 bg-gold/10 text-gold" };
  if (tier === "HIGH_RISK" || tier === "REJECT") return { label: "风控规避", cls: "border-down/45 bg-down/10 text-down" };
  return { label: "盘口观察", cls: "border-hairline bg-subtle text-ink2" };
}

interface AuctionCandidateCardsProps {
  strategyFilter: AuctionStrategyFilter;
  onChangeStrategyFilter: (next: AuctionStrategyFilter) => void;
  strategyCounts: Record<string, number>;
  candidates: AuctionCandidateItem[];
  tradeDate: string;
  onSelectStock: (symbol: string) => void;
  onAddToPool: (symbol: string, stratLabel: string) => void;
}

export function AuctionCandidateCards({
  strategyFilter,
  onChangeStrategyFilter,
  strategyCounts,
  candidates,
  tradeDate,
  onSelectStock,
  onAddToPool,
}: AuctionCandidateCardsProps) {
  const [expandedSym, setExpandedSym] = useState<string | null>(null);
  const [traceData, setTraceData] = useState<Record<string, Record<string, unknown>>>({});
  const [traceLoading, setTraceLoading] = useState<string | null>(null);

  const toggleDetail = async (symbol: string) => {
    if (expandedSym === symbol) {
      setExpandedSym(null);
      return;
    }
    setExpandedSym(symbol);
    if (!traceData[symbol]) {
      setTraceLoading(symbol);
      try {
        const res = await callAuctionApi.getAuctionTraceDetail(symbol, tradeDate);
        setTraceData((prev) => ({ ...prev, [symbol]: res }));
      } catch {
        // Inline fallback relies on candidate brief when trace requires login or is absent
      } finally {
        setTraceLoading(null);
      }
    }
  };

  return (
    <div className="space-y-3 rounded-lg border border-hairline bg-panel p-3">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {STRATEGY_PILLS.map((pill) => {
            const active = strategyFilter === pill.key;
            const cnt = strategyCounts[pill.key] ?? 0;
            return (
              <button
                key={pill.key}
                type="button"
                onClick={() => onChangeStrategyFilter(pill.key)}
                className={`flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11px] transition-colors ${
                  active
                    ? "border-optic/60 bg-optic/15 font-bold text-optic"
                    : "border-hairline bg-subtle/50 text-ink2 hover:text-ink1"
                }`}
              >
                <span>{pill.label}</span>
                <span className="font-mono-num rounded bg-panel px-1 text-[10px] text-ink1">
                  {cnt}
                </span>
              </button>
            );
          })}
        </div>
        <span className="font-mono-num text-[11px] text-ink2">
          当前命中 <b className="text-ink1">{candidates.length}</b> 只可交易候选
        </span>
      </div>

      {candidates.length === 0 ? (
        <div className="rounded border border-dashed border-hairline px-4 py-10 text-center text-xs text-ink2">
          该战法窗口暂无满足量价与题材门槛的竞价候选股
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-2.5 xl:grid-cols-2">
          {candidates.map((item) => {
            const badge = verdictBadge(item.verdict_tier);
            const seal = SEAL_LABELS[item.seal_state] ?? SEAL_LABELS.none;
            const isOpen = expandedSym === item.symbol;
            const safeProb = Number.isFinite(item.dual_ai_prob) ? item.dual_ai_prob : 0;
            const safeHunter = Number.isFinite(item.hunter_score) ? item.hunter_score : 0;
            const safeK3 = Number.isFinite(item.k3_risk) ? item.k3_risk : 0;
            const brief = item.brief || {};
            const trc = traceData[item.symbol];
            const modeText = item.engine_mode === "大模型双通道" ? "双视角研判" : "量化规则视图";

            return (
              <div
                key={item.symbol}
                className="rounded-lg border border-hairline bg-subtle/35 p-3 transition-colors hover:border-optic/45"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${badge.cls}`}>
                        {badge.label}
                      </span>
                      <button
                        type="button"
                        onClick={() => onSelectStock(item.symbol)}
                        className="text-left text-xs font-bold text-ink1 hover:text-optic"
                      >
                        {item.name}
                      </button>
                      <span className="font-mono-num text-[10.5px] text-ink2">{item.code}</span>
                      <span className="rounded bg-panel px-1.5 py-0.5 text-[10px] text-gold">
                        {item.sector_name || "A股"} · 强{item.sector_score}
                      </span>
                      <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${seal.cls}`}>
                        {seal.label}
                      </span>
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-1">
                      {(item.strategy_labels || []).map((lbl) => (
                        <span
                          key={lbl}
                          className="rounded border border-optic/30 bg-optic/10 px-1.5 py-0.5 text-[10px] text-optic"
                        >
                          {lbl}
                        </span>
                      ))}
                      <span className="rounded bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
                        {modeText}
                      </span>
                    </div>
                  </div>

                  <div className="text-right">
                    <div className="font-mono-num text-sm font-bold text-ink1">
                      {fmtPrice(item.m_price)}
                    </div>
                    <div
                      className={`font-mono-num text-xs font-bold ${
                        item.auc_pct_chg >= 0 ? "text-up" : "text-down"
                      }`}
                    >
                      {fmtPct(item.auc_pct_chg)}
                    </div>
                  </div>
                </div>

                <div className="font-mono-num mt-2.5 grid grid-cols-5 gap-1.5 rounded border border-hairline bg-panel px-2 py-1.5 text-[10.5px]">
                  <div>
                    <div className="text-[9.5px] text-ink2">胜率评估</div>
                    <div className="font-bold text-up">{safeProb.toFixed(0)}分</div>
                  </div>
                  <div>
                    <div className="text-[9.5px] text-ink2">猎手规则</div>
                    <div className="font-bold text-gold">{safeHunter.toFixed(0)}分</div>
                  </div>
                  <div>
                    <div className="text-[9.5px] text-ink2">风控扣分</div>
                    <div className={safeK3 >= 45 ? "font-bold text-down" : "text-ink1"}>
                      {safeK3.toFixed(0)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[9.5px] text-ink2">竞价额</div>
                    <div className="text-ink1">{item.auc_amt_yi.toFixed(2)}亿</div>
                  </div>
                  <div>
                    <div className="text-[9.5px] text-ink2">占昨量</div>
                    <div className="text-ink1">{item.auc_to_pre_vol_pct.toFixed(1)}%</div>
                  </div>
                </div>

                {(item.veto_reasons.length > 0 || item.chg_risk_flag) && (
                  <div className="mt-2 flex flex-wrap items-center gap-1 text-[10px] text-down">
                    <AlertTriangle className="h-3 w-3 shrink-0" />
                    {item.chg_risk_flag && <span>高开追高风险</span>}
                    {item.veto_reasons.map((r) => (
                      <span key={r} className="rounded bg-down/10 px-1.5 py-0.5">
                        {r}
                      </span>
                    ))}
                  </div>
                )}

                <div className="mt-2.5 flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => void toggleDetail(item.symbol)}
                    className="flex items-center gap-1 text-[11px] text-ink2 hover:text-ink1"
                  >
                    {isOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                    <span>查看八维盘口拆解</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => onAddToPool(item.symbol, item.strategy_labels[0] || "早盘竞价精选")}
                    className="flex items-center gap-1 rounded bg-optic px-2.5 py-1 text-[11px] font-semibold text-slate-950 hover:opacity-90"
                  >
                    <Plus className="h-3 w-3" />
                    加入作战池
                  </button>
                </div>

                {isOpen && (
                  <div className="mt-2.5 space-y-1.5 rounded border border-hairline bg-panel p-2.5 text-[11px] text-ink2">
                    {traceLoading === item.symbol ? (
                      <div>正在加载完整评分依据...</div>
                    ) : (
                      <>
                        <div className="flex items-center gap-1 font-semibold text-ink1">
                          <ShieldCheck className="h-3.5 w-3.5 text-optic" />
                          <span>八维结构化依据（竞价净额 {item.auc_net_wan.toFixed(0)} 万 · 板块第 {item.peer_rank} 名）</span>
                        </div>
                        <div className="grid grid-cols-2 gap-1 text-[10.5px]">
                          <span>十日涨幅：{String(brief.ret_10d ?? "--")}%</span>
                          <span>昨日连板：{String(brief.prev_boards ?? 0)} 板</span>
                          <span>流通市值：{String(brief.circ_mv_yi ?? "--")} 亿</span>
                          <span>竞价量比：{item.auc_vol_ratio.toFixed(1)} 倍</span>
                        </div>
                        {trc && typeof trc.rationale === "string" && trc.rationale && (
                          <div className="rounded bg-subtle/60 px-2 py-1 text-ink1">
                            {trc.rationale}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
