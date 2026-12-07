"use client";

import Link from "next/link";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Compass,
  ExternalLink,
  FolderPlus,
  LineChart,
  MessageSquare,
  ShieldCheck,
  Star,
  X,
} from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type {
  AgentCatalystItem,
  AgentPickItem,
  AgentProposalItem,
  StockAgentVerdictPayload,
} from "@/types/tradingAgent";
import { gradeCls, gradeTitle, shortCode } from "./warRoomFormat";

interface WarRoomConclusionPaneProps {
  selectedPick: AgentPickItem | null;
  selectedCatalyst: AgentCatalystItem | null;
  stockVerdict: StockAgentVerdictPayload | null;
  focusedSymbol: string;
  focusedName: string;
  pendingProposals: AgentProposalItem[];
  actingKey: string;
  onPickAction: (
    pick: AgentPickItem,
    action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST" | "DISMISS"
  ) => void;
  onDirectAddPool: (symbol: string) => void;
  onDirectAddWatchlist: (symbol: string) => void;
  onJumpWatchChart: (symbol: string) => void;
  onAskFocusedStock: (symbol: string, name: string) => void;
  onResolveProposal: (proposalId: string, decision: "ACCEPT" | "REJECT") => void;
}

export function WarRoomConclusionPane({
  selectedPick,
  selectedCatalyst,
  stockVerdict,
  focusedSymbol,
  focusedName,
  pendingProposals,
  actingKey,
  onPickAction,
  onDirectAddPool,
  onDirectAddWatchlist,
  onJumpWatchChart,
  onAskFocusedStock,
  onResolveProposal,
}: WarRoomConclusionPaneProps) {
  const effectivePick = selectedPick ?? stockVerdict?.pick ?? null;
  const effectiveCatalyst = selectedCatalyst ?? stockVerdict?.catalyst ?? null;
  const displaySymbol = effectivePick?.symbol || focusedSymbol || "";
  const displayName = effectivePick?.name || focusedName || shortCode(displaySymbol);

  return (
    <section className="flex min-h-0 flex-col bg-rail lg:col-span-4">
      <div className="flex items-center justify-between border-b border-hairline bg-panel px-3 py-2">
        <span className="text-xs font-bold text-ink1">焦点结论与一键入池</span>
        {displaySymbol && (
          <span className="font-mono-num text-[10.5px] text-ink2">{displaySymbol}</span>
        )}
      </div>

      <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto p-3 text-[11.5px]">
        {/* Pending Action Proposals Strip */}
        {pendingProposals.length > 0 && (
          <div className="space-y-1.5 rounded-xl border border-gold/45 bg-gold/8 p-2.5">
            <div className="flex items-center gap-1 text-[11px] font-bold text-gold">
              <ShieldCheck className="h-3.5 w-3.5" />
              待确认作战提案（{pendingProposals.length}）
            </div>
            {pendingProposals.slice(0, 3).map((prop) => (
              <div
                key={prop.proposal_id}
                className="rounded-lg border border-hairline bg-panel p-2 text-[11px]"
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="font-semibold text-ink1">{prop.title}</span>
                  <span className="font-mono-num text-[10px] text-gold">{shortCode(prop.symbol)}</span>
                </div>
                <p className="mt-0.5 text-[10.5px] text-ink2">{prop.rationale}</p>
                <div className="mt-1.5 flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => onResolveProposal(prop.proposal_id, "ACCEPT")}
                    className="inline-flex flex-1 items-center justify-center gap-1 rounded bg-optic px-2 py-1 text-[10.5px] font-semibold text-slate-950 hover:opacity-90"
                  >
                    <Check className="h-3 w-3" />
                    采纳写回
                  </button>
                  <button
                    type="button"
                    onClick={() => onResolveProposal(prop.proposal_id, "REJECT")}
                    className="inline-flex items-center justify-center rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] text-ink2 hover:text-ink1"
                  >
                    <X className="h-3 w-3" />
                    忽略
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        {effectivePick ? (
          <>
            {/* Hero Stock Verdict + Key Price Targets */}
            <div className="rounded-xl border border-hairline bg-panel p-3">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span
                      className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${gradeCls(
                        effectivePick.grade
                      )}`}
                    >
                      {gradeTitle(effectivePick.grade)}
                    </span>
                    <span className="text-sm font-bold text-ink1">{effectivePick.name}</span>
                    <span className="font-mono-num text-xs text-ink2">
                      {shortCode(effectivePick.symbol)}
                    </span>
                    <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                      {effectivePick.industry || "A股"}
                    </span>
                  </div>
                </div>
                <div className="font-mono-num shrink-0 text-right">
                  {Number(effectivePick.quant_facts.price ?? 0) > 0 && (
                    <div className="text-sm font-bold text-ink1">
                      {fmtPrice(Number(effectivePick.quant_facts.price ?? 0))}
                    </div>
                  )}
                  <div
                    className={`text-[11px] font-bold ${
                      Number(effectivePick.quant_facts.pct_chg ?? 0) >= 0 ? "text-up" : "text-down"
                    }`}
                  >
                    {fmtPct(Number(effectivePick.quant_facts.pct_chg ?? 0))}
                  </div>
                </div>
              </div>

              <p className="mt-2 text-[11.5px] leading-relaxed text-ink2">
                {effectivePick.conviction_summary}
              </p>

              {/* 3 Key Price Boxes */}
              <div className="font-mono-num mt-2.5 grid grid-cols-3 gap-1.5 text-center">
                <div className="rounded-lg border border-gold/30 bg-gold/8 px-2 py-1.5">
                  <div className="text-[9.5px] text-ink2">低吸甜区</div>
                  <div className="mt-0.5 text-[11px] font-bold text-gold">
                    {fmtPrice(effectivePick.strike_low)}~{fmtPrice(effectivePick.strike_high)}
                  </div>
                </div>
                <div className="rounded-lg border border-down/30 bg-down/8 px-2 py-1.5">
                  <div className="text-[9.5px] text-ink2">纪律止损</div>
                  <div className="mt-0.5 text-[11px] font-bold text-down">
                    {fmtPrice(effectivePick.stop_price)}
                  </div>
                </div>
                <div className="rounded-lg border border-up/30 bg-up/8 px-2 py-1.5">
                  <div className="text-[9.5px] text-ink2">波段目标</div>
                  <div className="mt-0.5 text-[11px] font-bold text-up">
                    {fmtPrice(effectivePick.target_price)}
                  </div>
                </div>
              </div>

              {/* Primary Action Buttons */}
              <div className="mt-2.5 grid grid-cols-2 gap-1.5">
                <button
                  type="button"
                  disabled={actingKey === `${effectivePick.pick_id}:ADD_RESEARCH_POOL`}
                  onClick={() => onPickAction(effectivePick, "ADD_RESEARCH_POOL")}
                  className="inline-flex items-center justify-center gap-1 rounded-lg bg-optic px-2.5 py-1.5 text-xs font-bold text-slate-950 hover:opacity-90 disabled:opacity-50"
                >
                  <FolderPlus className="h-3.5 w-3.5" />
                  加入明日作战池
                </button>
                <button
                  type="button"
                  disabled={actingKey === `${effectivePick.pick_id}:ADD_WATCHLIST`}
                  onClick={() => onPickAction(effectivePick, "ADD_WATCHLIST")}
                  className="inline-flex items-center justify-center gap-1 rounded-lg border border-gold/50 bg-gold/10 px-2.5 py-1.5 text-xs font-semibold text-gold hover:bg-gold hover:text-slate-950 disabled:opacity-50"
                >
                  <Star className="h-3.5 w-3.5" />
                  加AI精选自选
                </button>
                <button
                  type="button"
                  onClick={() => onJumpWatchChart(effectivePick.symbol)}
                  className="inline-flex items-center justify-center gap-1 rounded-lg border border-hairline bg-subtle px-2.5 py-1.5 text-[11px] font-semibold text-ink1 hover:border-optic"
                >
                  <LineChart className="h-3.5 w-3.5 text-optic" />
                  看实盘K线
                </button>
                <button
                  type="button"
                  onClick={() => onAskFocusedStock(effectivePick.symbol, effectivePick.name)}
                  className="inline-flex items-center justify-center gap-1 rounded-lg border border-hairline bg-subtle px-2.5 py-1.5 text-[11px] font-semibold text-ink1 hover:border-optic"
                >
                  <MessageSquare className="h-3.5 w-3.5 text-optic" />
                  问参谋深挖
                </button>
              </div>
            </div>

            {/* Bullish Evidence */}
            {effectivePick.bull_points.length > 0 && (
              <div className="rounded-xl border border-hairline bg-panel p-3">
                <div className="mb-1.5 flex items-center gap-1.5 text-xs font-bold text-up">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  看好理由（多头共振）
                </div>
                <div className="space-y-1.5">
                  {effectivePick.bull_points.map((bp, idx) => (
                    <div key={idx} className="rounded-lg bg-subtle/70 p-2">
                      <div className="font-semibold text-ink1">{bp.label}</div>
                      <div className="mt-0.5 text-[11px] text-ink2">{bp.detail}</div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Risk Counterpoints */}
            {effectivePick.risk_counterpoints.length > 0 && (
              <div className="rounded-xl border border-purpleWarn/40 bg-purpleWarn/5 p-3">
                <div className="mb-1.5 flex items-center gap-1.5 text-xs font-bold text-purpleWarn">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  避坑提醒（反方风险）
                </div>
                <ul className="space-y-1 text-[11px] text-ink1">
                  {effectivePick.risk_counterpoints.map((rp, i) => (
                    <li key={i} className="flex items-start gap-1.5">
                      <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-purpleWarn" />
                      <span>{rp}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Quant Anchors & Cross-Module Links */}
            <div className="rounded-xl border border-hairline bg-panel p-3">
              <div className="mb-2 text-xs font-bold text-ink1">均线、筹码与关联板块</div>
              <div className="font-mono-num grid grid-cols-2 gap-1.5 text-[11px]">
                <div className="rounded bg-subtle px-2 py-1 text-ink2">
                  5日线{" "}
                  <strong className="text-ink1">
                    {fmtPrice(Number(effectivePick.quant_facts.ma5 ?? 0))}
                  </strong>
                </div>
                <div className="rounded bg-subtle px-2 py-1 text-ink2">
                  10日线{" "}
                  <strong className="text-ink1">
                    {fmtPrice(Number(effectivePick.quant_facts.ma10 ?? 0))}
                  </strong>
                </div>
                <div className="rounded bg-subtle px-2 py-1 text-ink2">
                  筹码峰{" "}
                  <strong className="text-ink1">
                    {fmtPrice(Number(effectivePick.quant_facts.peak_chip ?? 0))}
                  </strong>
                </div>
                <div className="rounded bg-subtle px-2 py-1 text-ink2">
                  板块涨停{" "}
                  <strong className="text-up">
                    {String(effectivePick.quant_facts.sec_zt ?? 0)} 家
                  </strong>
                </div>
                <div className="rounded bg-subtle px-2 py-1 text-ink2">
                  拥挤度{" "}
                  <strong className="text-ink1">
                    {String(effectivePick.quant_facts.crowd_score ?? 0)} 分
                  </strong>
                </div>
                <div className="rounded bg-subtle px-2 py-1 text-ink2">
                  异动余量{" "}
                  <strong className="text-ink1">
                    {String(effectivePick.quant_facts.anomaly_room_pct ?? 100)}%
                  </strong>
                </div>
              </div>
              {effectiveCatalyst && (
                <div className="mt-2 border-t border-hairline pt-2 text-[11px] text-ink2">
                  关联主线催化：<strong className="text-ink1">{effectiveCatalyst.title}</strong>
                </div>
              )}
              <div className="mt-2 flex flex-wrap gap-1.5">
                {effectivePick.atlas_track_key && (
                  <Link
                    href={`/atlas?track=${encodeURIComponent(effectivePick.atlas_track_key)}${
                      effectivePick.atlas_part_id
                        ? `&part=${encodeURIComponent(effectivePick.atlas_part_id)}`
                        : ""
                    }`}
                    className="inline-flex items-center gap-1 rounded border border-gold/40 bg-gold/10 px-2 py-1 text-[10.5px] font-semibold text-gold hover:bg-gold hover:text-slate-950"
                  >
                    <Compass className="h-3 w-3" />
                    打开产业全景
                  </Link>
                )}
                <Link
                  href="/theme"
                  className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] font-semibold text-ink1 hover:border-optic"
                >
                  <ExternalLink className="h-3 w-3" />
                  查看题材异动
                </Link>
              </div>
            </div>
          </>
        ) : displaySymbol ? (
          <div className="space-y-3 rounded-xl border border-hairline bg-panel p-3.5">
            <div className="flex items-center justify-between">
              <div className="text-sm font-bold text-ink1">{displayName}</div>
              <span className="font-mono-num text-xs text-ink2">{displaySymbol}</span>
            </div>
            <p className="text-[11px] leading-relaxed text-ink2">
              该股暂未命中今日自动精选池，但你可以直接让中间参谋实时诊股、核验龙虎榜与均线，或一键加入作战池与自选盯盘。
            </p>
            <div className="grid grid-cols-2 gap-1.5">
              <button
                type="button"
                onClick={() => onAskFocusedStock(displaySymbol, displayName)}
                className="inline-flex items-center justify-center gap-1 rounded-lg bg-optic px-2.5 py-1.5 text-xs font-bold text-slate-950 hover:opacity-90"
              >
                <MessageSquare className="h-3.5 w-3.5" />
                实时诊此股
              </button>
              <button
                type="button"
                onClick={() => onJumpWatchChart(displaySymbol)}
                className="inline-flex items-center justify-center gap-1 rounded-lg border border-hairline bg-subtle px-2.5 py-1.5 text-xs font-semibold text-ink1 hover:border-optic"
              >
                <LineChart className="h-3.5 w-3.5 text-optic" />
                看实盘K线
              </button>
              <button
                type="button"
                onClick={() => onDirectAddPool(displaySymbol)}
                className="inline-flex items-center justify-center gap-1 rounded-lg border border-optic/45 bg-optic/10 px-2.5 py-1.5 text-[11px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
              >
                <FolderPlus className="h-3.5 w-3.5" />
                加入作战池
              </button>
              <button
                type="button"
                onClick={() => onDirectAddWatchlist(displaySymbol)}
                className="inline-flex items-center justify-center gap-1 rounded-lg border border-gold/45 bg-gold/10 px-2.5 py-1.5 text-[11px] font-semibold text-gold hover:bg-gold hover:text-slate-950"
              >
                <Star className="h-3.5 w-3.5" />
                加AI精选自选
              </button>
            </div>
          </div>
        ) : (
          <div className="rounded-xl border border-hairline bg-panel p-5 text-center text-[11.5px] leading-relaxed text-ink2">
            点击左侧任意「今日精选」标的，或在中间对话里筛选题材股票，这里会自动展示低吸止损位、看好理由、避坑风险与一键入池按钮。
          </div>
        )}
      </div>
    </section>
  );
}
