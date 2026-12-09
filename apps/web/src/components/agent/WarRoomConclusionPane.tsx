"use client";

import Link from "next/link";
import {
  AlertTriangle,
  CheckCircle2,
  Compass,
  ExternalLink,
  FolderPlus,
  LineChart,
  MessageSquare,
  Star,
} from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { PriceRulerBar } from "@/components/shared/PriceRulerBar";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type {
  AgentCatalystItem,
  AgentPickItem,
  StockAgentVerdictPayload,
} from "@/types/tradingAgent";
import { gradeCls, gradeTitle, shortCode } from "./warRoomFormat";

interface WarRoomConclusionPaneProps {
  selectedPick: AgentPickItem | null;
  selectedCatalyst: AgentCatalystItem | null;
  stockVerdict: StockAgentVerdictPayload | null;
  focusedSymbol: string;
  focusedName: string;
  actingKey: string;
  picksQueue?: QuickViewQueueContext;
  onPickAction: (
    pick: AgentPickItem,
    action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST" | "DISMISS"
  ) => void;
  onDirectAddPool: (symbol: string) => void;
  onDirectAddWatchlist: (symbol: string) => void;
  onInspectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onJumpWatchChart: (symbol: string) => void;
  onAskFocusedStock: (symbol: string, name: string) => void;
}

export function WarRoomConclusionPane({
  selectedPick,
  selectedCatalyst,
  stockVerdict,
  focusedSymbol,
  focusedName,
  actingKey,
  picksQueue,
  onPickAction,
  onDirectAddPool,
  onDirectAddWatchlist,
  onInspectStock,
  onJumpWatchChart,
  onAskFocusedStock,
}: WarRoomConclusionPaneProps) {
  const effectivePick = selectedPick ?? stockVerdict?.pick ?? null;
  const effectiveCatalyst = selectedCatalyst ?? stockVerdict?.catalyst ?? null;
  const displaySymbol = effectivePick?.symbol || focusedSymbol || "";
  const displayName = effectivePick?.name || focusedName || shortCode(displaySymbol);

  if (!effectivePick && !displaySymbol) {
    return (
      <section className="flex min-h-0 flex-col bg-canvas lg:col-span-7">
        <div className="flex flex-1 items-center justify-center p-6">
          <div className="max-w-md rounded-2xl border border-hairline bg-panel p-6 text-center">
            <div className="text-sm font-bold text-ink1">选择一只标的查看完整决策卡</div>
            <p className="mt-2 text-xs leading-relaxed text-ink2">
              点选左侧「今日精选」标的后，这里会展示止损与低吸区间标尺、均线筹码锚点，以及多空双方的共振与避坑对照。
            </p>
          </div>
        </div>
      </section>
    );
  }

  if (!effectivePick) {
    return (
      <section className="flex min-h-0 flex-col bg-canvas lg:col-span-7">
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          <div className="space-y-4 rounded-2xl border border-hairline bg-panel p-5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => onInspectStock(displaySymbol, picksQueue)}
                  title="点击查看K线、筹码与多空情报详情"
                  className="text-base font-bold text-ink1 hover:text-optic hover:underline"
                >
                  {displayName}
                </button>
                <span className="font-mono-num text-xs text-ink2">{shortCode(displaySymbol)}</span>
              </div>
              <span className="rounded-md border border-hairline bg-subtle px-2 py-0.5 text-[11px] text-ink2">
                暂未入选今日精选池
              </span>
            </div>
            <p className="text-xs leading-relaxed text-ink2">
              该股暂未命中今日自动精选筛选条件，你可以一键唤起交易参谋现场核验量价、龙虎榜与拥挤度，或直接加入作战池与自选盯盘。
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => onAskFocusedStock(displaySymbol, displayName)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-optic px-3 py-1.5 text-xs font-bold text-slate-950 hover:opacity-90"
              >
                <MessageSquare className="h-3.5 w-3.5" />
                问参谋实时诊股
              </button>
              <button
                type="button"
                onClick={() => onDirectAddPool(displaySymbol)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-optic/45 bg-optic/10 px-3 py-1.5 text-xs font-semibold text-optic hover:bg-optic hover:text-slate-950"
              >
                <FolderPlus className="h-3.5 w-3.5" />
                加入作战池
              </button>
              <button
                type="button"
                onClick={() => onDirectAddWatchlist(displaySymbol)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-gold/45 bg-gold/10 px-3 py-1.5 text-xs font-semibold text-gold hover:bg-gold hover:text-slate-950"
              >
                <Star className="h-3.5 w-3.5" />
                加精选自选
              </button>
              <button
                type="button"
                onClick={() => onInspectStock(displaySymbol, picksQueue)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-optic/45 bg-optic/10 px-3 py-1.5 text-xs font-semibold text-optic hover:bg-optic hover:text-slate-950"
              >
                <LineChart className="h-3.5 w-3.5" />
                个股详情
              </button>
              <FollowToggleButton
                targetType="STOCK"
                targetKey={displaySymbol}
                targetName={displayName}
                size="sm"
              />
              <button
                type="button"
                onClick={() => onJumpWatchChart(displaySymbol)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-subtle px-3 py-1.5 text-xs font-semibold text-ink1 hover:border-optic"
              >
                <ExternalLink className="h-3.5 w-3.5 text-optic" />
                全屏盯盘
              </button>
            </div>
          </div>
        </div>
      </section>
    );
  }

  const price = safeNum(effectivePick.quant_facts.price, 0);
  const pctChg = safeNum(effectivePick.quant_facts.pct_chg, 0);
  const ma5 = safeNum(effectivePick.quant_facts.ma5, 0);
  const ma10 = safeNum(effectivePick.quant_facts.ma10, 0);
  const peakChip = safeNum(effectivePick.quant_facts.peak_chip, 0);
  const secZt = safeNum(effectivePick.quant_facts.sec_zt, 0);
  const crowdScore = safeNum(effectivePick.quant_facts.crowd_score, 0);
  const anomalyRoom = safeNum(effectivePick.quant_facts.anomaly_room_pct, 100);

  return (
    <section className="flex min-h-0 flex-col bg-canvas lg:col-span-7">
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
        {/* 1. Hero Header + Conclusion + Action Bar */}
        <div className="rounded-2xl border border-hairline bg-panel p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`rounded border px-2 py-0.5 text-[11px] font-bold ${gradeCls(
                    effectivePick.grade
                  )}`}
                >
                  {gradeTitle(effectivePick.grade)}
                </span>
                <button
                  type="button"
                  onClick={() => onInspectStock(effectivePick.symbol, picksQueue)}
                  title="点击查看K线、筹码与多空情报详情"
                  className="text-base font-bold text-ink1 hover:text-optic hover:underline"
                >
                  {effectivePick.name}
                </button>
                <button
                  type="button"
                  onClick={() => onInspectStock(effectivePick.symbol, picksQueue)}
                  className="font-mono-num text-xs text-ink2 hover:text-optic"
                >
                  {shortCode(effectivePick.symbol)}
                </button>
                <span className="rounded bg-subtle px-2 py-0.5 text-[11px] text-ink2">
                  {effectivePick.industry || "A股"}
                </span>
                <span
                  className={`rounded px-2 py-0.5 text-[10.5px] font-medium ${
                    stockVerdict?.engine_mode?.includes("大模型")
                      ? "bg-optic/15 text-optic"
                      : "bg-subtle text-ink2"
                  }`}
                >
                  {stockVerdict?.engine_mode?.includes("大模型") ? "大模型研判" : "量化规则视图"}
                </span>
              </div>
              <p className="text-xs leading-relaxed text-ink1">{effectivePick.conviction_summary}</p>
            </div>

            <div className="font-mono-num shrink-0 text-right">
              {price > 0 && <div className="text-lg font-bold text-ink1">{fmtPrice(price)}</div>}
              <div
                className={`text-xs font-bold ${pctChg >= 0 ? "text-up" : "text-down"}`}
              >
                {fmtPct(pctChg)}
              </div>
            </div>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-hairline/70 pt-3">
            <button
              type="button"
              disabled={actingKey === `${effectivePick.pick_id}:ADD_RESEARCH_POOL`}
              onClick={() => onPickAction(effectivePick, "ADD_RESEARCH_POOL")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-optic px-3 py-1.5 text-xs font-bold text-slate-950 transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              <FolderPlus className="h-3.5 w-3.5" />
              加入明日作战池
            </button>
            <button
              type="button"
              disabled={actingKey === `${effectivePick.pick_id}:ADD_WATCHLIST`}
              onClick={() => onPickAction(effectivePick, "ADD_WATCHLIST")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-gold/45 bg-gold/10 px-3 py-1.5 text-xs font-semibold text-gold transition-colors hover:bg-gold hover:text-slate-950 disabled:opacity-50"
            >
              <Star className="h-3.5 w-3.5" />
              加精选自选
            </button>
            <button
              type="button"
              onClick={() => onInspectStock(effectivePick.symbol, picksQueue)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-optic/45 bg-optic/10 px-3 py-1.5 text-xs font-semibold text-optic transition-colors hover:bg-optic hover:text-slate-950"
            >
              <LineChart className="h-3.5 w-3.5" />
              个股详情
            </button>
            <FollowToggleButton
              targetType="STOCK"
              targetKey={effectivePick.symbol}
              targetName={effectivePick.name}
              size="sm"
            />
            <button
              type="button"
              onClick={() => onJumpWatchChart(effectivePick.symbol)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-subtle px-3 py-1.5 text-xs font-semibold text-ink1 transition-colors hover:border-optic"
            >
              <ExternalLink className="h-3.5 w-3.5 text-optic" />
              全屏盯盘
            </button>
            <button
              type="button"
              onClick={() => onAskFocusedStock(effectivePick.symbol, effectivePick.name)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-optic/45 bg-optic/10 px-3 py-1.5 text-xs font-semibold text-optic transition-colors hover:bg-optic hover:text-slate-950"
            >
              <MessageSquare className="h-3.5 w-3.5" />
              问参谋深挖
            </button>
          </div>
        </div>

        {/* 2. Price Ruler + Compact Metric Strip + Context Links */}
        <div className="space-y-3 rounded-2xl border border-hairline bg-panel p-4">
          {price > 0 ? (
            <PriceRulerBar
              price={price}
              stopPrice={effectivePick.stop_price}
              strikeLow={effectivePick.strike_low}
              strikeHigh={effectivePick.strike_high}
              targetPrice={effectivePick.target_price}
              ma5={ma5}
              ma10={ma10}
              peakChip={peakChip}
              symbol={effectivePick.symbol}
              name={effectivePick.name}
            />
          ) : (
            <div className="font-mono-num grid grid-cols-3 gap-2 text-center">
              <div className="rounded-lg border border-gold/30 bg-gold/8 px-3 py-2">
                <div className="text-[10.5px] text-ink2">低吸甜区</div>
                <div className="mt-0.5 text-xs font-bold text-gold">
                  {fmtPrice(effectivePick.strike_low)} ~ {fmtPrice(effectivePick.strike_high)}
                </div>
              </div>
              <div className="rounded-lg border border-down/30 bg-down/8 px-3 py-2">
                <div className="text-[10.5px] text-ink2">纪律止损</div>
                <div className="mt-0.5 text-xs font-bold text-down">
                  {fmtPrice(effectivePick.stop_price)}
                </div>
              </div>
              <div className="rounded-lg border border-up/30 bg-up/8 px-3 py-2">
                <div className="text-[10.5px] text-ink2">波段目标</div>
                <div className="mt-0.5 text-xs font-bold text-up">
                  {fmtPrice(effectivePick.target_price)}
                </div>
              </div>
            </div>
          )}

          <div className="font-mono-num grid grid-cols-3 gap-2 text-xs sm:grid-cols-6">
            <div className="rounded-lg bg-subtle/80 px-2.5 py-2">
              <div className="text-[10px] text-ink2">5日线</div>
              <div className="mt-0.5 font-semibold text-ink1">{ma5 > 0 ? fmtPrice(ma5) : "--"}</div>
            </div>
            <div className="rounded-lg bg-subtle/80 px-2.5 py-2">
              <div className="text-[10px] text-ink2">10日线</div>
              <div className="mt-0.5 font-semibold text-ink1">{ma10 > 0 ? fmtPrice(ma10) : "--"}</div>
            </div>
            <div className="rounded-lg bg-subtle/80 px-2.5 py-2">
              <div className="text-[10px] text-ink2">筹码峰</div>
              <div className="mt-0.5 font-semibold text-ink1">
                {peakChip > 0 ? fmtPrice(peakChip) : "--"}
              </div>
            </div>
            <div className="rounded-lg bg-subtle/80 px-2.5 py-2">
              <div className="text-[10px] text-ink2">板块涨停</div>
              <div className="mt-0.5 font-semibold text-up">{secZt} 家</div>
            </div>
            <div className="rounded-lg bg-subtle/80 px-2.5 py-2">
              <div className="text-[10px] text-ink2">拥挤度</div>
              <div
                className={`mt-0.5 font-semibold ${
                  crowdScore >= 75 ? "text-purpleWarn" : "text-ink1"
                }`}
              >
                {crowdScore} 分
              </div>
            </div>
            <div className="rounded-lg bg-subtle/80 px-2.5 py-2">
              <div className="text-[10px] text-ink2">异动余量</div>
              <div
                className={`mt-0.5 font-semibold ${
                  anomalyRoom <= 20 ? "text-purpleWarn" : "text-ink1"
                }`}
              >
                {anomalyRoom}%
              </div>
            </div>
          </div>

          {(effectiveCatalyst || effectivePick.atlas_track_key) && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline/70 pt-2.5 text-[11px]">
              <div className="min-w-0 truncate text-ink2">
                {effectiveCatalyst ? (
                  <>
                    关联主线：<strong className="text-ink1">{effectiveCatalyst.title}</strong>
                  </>
                ) : (
                  <span>主线产业图谱联动</span>
                )}
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                {effectivePick.atlas_track_key && (
                  <Link
                    href={`/atlas?track=${encodeURIComponent(effectivePick.atlas_track_key)}${
                      effectivePick.atlas_part_id
                        ? `&part=${encodeURIComponent(effectivePick.atlas_part_id)}`
                        : ""
                    }`}
                    className="inline-flex items-center gap-1 rounded border border-gold/40 bg-gold/10 px-2 py-0.5 font-semibold text-gold hover:bg-gold hover:text-slate-950"
                  >
                    <Compass className="h-3 w-3" />
                    产业全景
                  </Link>
                )}
                <Link
                  href="/theme"
                  className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-0.5 font-semibold text-ink1 hover:border-optic"
                >
                  <ExternalLink className="h-3 w-3" />
                  题材异动
                </Link>
              </div>
            </div>
          )}
        </div>

        {/* 3. Side-by-Side Bullish vs Risk Counterpoints */}
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <div className="rounded-2xl border border-hairline bg-panel p-4">
            <div className="mb-2.5 flex items-center gap-1.5 text-xs font-bold text-up">
              <CheckCircle2 className="h-4 w-4" />
              看好理由（多头共振）
            </div>
            {effectivePick.bull_points.length === 0 ? (
              <p className="text-xs text-ink2">暂无额外多头细项，可点击上方「问参谋深挖」补充推演。</p>
            ) : (
              <ul className="space-y-2.5 text-xs">
                {effectivePick.bull_points.map((bp, idx) => (
                  <li key={idx} className="border-l-2 border-up/50 pl-2.5">
                    <div className="font-semibold text-ink1">{bp.label}</div>
                    <div className="mt-0.5 text-[11.5px] leading-relaxed text-ink2">{bp.detail}</div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="rounded-2xl border border-purpleWarn/35 bg-purpleWarn/5 p-4">
            <div className="mb-2.5 flex items-center gap-1.5 text-xs font-bold text-purpleWarn">
              <AlertTriangle className="h-4 w-4" />
              避坑提醒（反方风险）
            </div>
            {effectivePick.risk_counterpoints.length === 0 ? (
              <p className="text-xs leading-relaxed text-ink2">
                暂未触发明显风险警示项，仍需严格执行上方纪律止损位。
              </p>
            ) : (
              <ul className="space-y-2 text-xs leading-relaxed text-ink1">
                {effectivePick.risk_counterpoints.map((rp, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-purpleWarn" />
                    <span>{rp}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
