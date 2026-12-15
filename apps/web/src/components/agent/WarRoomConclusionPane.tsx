"use client";

import Link from "next/link";
import { DismissPick } from "./DismissPick";
import { PickObservations, PickSources } from "./PickObservations";
import { ResearchStart } from "./ResearchStart";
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
import { TacticalLaunch } from "@/components/workstation/TacticalLaunch";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type { AgentCatalystItem, AgentPickItem, StockAgentVerdictPayload } from "@/types/tradingAgent";
import { SetupBadge } from "./SetupControls";
import { pickSetup } from "./pickSetup";
import { gradeCls, gradeTitle, shortCode, formatIntelText } from "./warRoomFormat";

const metricCell = "rounded-[5px] border border-hairline bg-subtle/80 p-2 [overflow-wrap:anywhere]";

interface WarRoomConclusionPaneProps {
  selectedPick: AgentPickItem | null;
  selectedCatalyst: AgentCatalystItem | null;
  stockVerdict: StockAgentVerdictPayload | null;
  focusedSymbol: string;
  focusedName: string;
  actingKey: string;
  picksQueue?: QuickViewQueueContext;
  onPickAction: (pick: AgentPickItem, action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST" | "DISMISS") => void;
  onDirectAddPool: (symbol: string) => void;
  onDirectAddWatchlist: (symbol: string) => void;
  onInspectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onJumpWatchChart: (symbol: string) => void;
  onAskFocusedStock: (symbol: string, name: string) => void;
  onAskPrompt: (prompt: string, symbol: string) => void;
}

export function WarRoomConclusionPane({
  selectedPick,
  selectedCatalyst,
  stockVerdict,
  focusedSymbol,
  actingKey,
  picksQueue,
  onPickAction,
  onDirectAddPool,
  onDirectAddWatchlist,
  onInspectStock,
  onJumpWatchChart,
  onAskFocusedStock,
  onAskPrompt,
}: WarRoomConclusionPaneProps) {
  const effectivePick = selectedPick ?? stockVerdict?.pick ?? null;
  const effectiveCatalyst =
    selectedCatalyst?.catalyst_id === effectivePick?.catalyst_id
      ? selectedCatalyst
      : (stockVerdict?.catalyst ?? null);
  const displaySymbol = effectivePick?.symbol || focusedSymbol || "";

  if (!effectivePick)
    return displaySymbol ? (
      <ResearchStart
        key={displaySymbol}
        selected={displaySymbol}
        onWatch={onJumpWatchChart}
        onAdd={onDirectAddWatchlist}
        onPlan={onDirectAddPool}
        onAsk={onAskPrompt}
      />
    ) : (
      <section className="pgc-surface grid place-items-center p-6 text-xs text-ink2 lg:col-span-7">
        从列表选择一只股票，查看研判依据。
      </section>
    );

  const setup = pickSetup(effectivePick);
  const price = safeNum(effectivePick.quant_facts?.price, 0);
  const complete =
    effectivePick.stop_price > 0 &&
    effectivePick.stop_price < effectivePick.strike_low &&
    effectivePick.strike_high >= effectivePick.strike_low &&
    effectivePick.target_price > effectivePick.strike_high;
  const pctChg = safeNum(effectivePick.quant_facts?.pct_chg, NaN);
  const ma5 = safeNum(effectivePick.quant_facts?.ma5, 0);
  const ma10 = safeNum(effectivePick.quant_facts?.ma10, 0);
  const peakChip = safeNum(effectivePick.quant_facts?.peak_chip, 0);
  const secZt = safeNum(effectivePick.quant_facts?.sec_zt, NaN);
  const crowdScore = safeNum(effectivePick.quant_facts?.crowd_score, NaN);
  const anomalyRoom = safeNum(effectivePick.quant_facts?.anomaly_room_pct, NaN);

  return (
    <section className="flex min-h-0 min-w-0 flex-col lg:col-span-7">
      <div className="min-h-0 flex-1 space-y-[var(--desk-gap)] lg:overflow-y-auto">
        {/* 1. Hero Header + Conclusion + Action Bar */}
        <div className="rounded-[var(--desk-round)] border border-hairline bg-panel p-4">
          <div className="flex items-start justify-between gap-3">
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
                <time className="font-mono-num text-xs text-ink2">{effectivePick.trade_date} 入选</time>
                {stockVerdict?.engine_mode && (
                  <span className="text-[11px] text-ink2">
                    {stockVerdict.engine_mode.includes("大模型")
                      ? "大模型研判"
                      : stockVerdict.engine_mode.includes("量化")
                        ? "量化规则视图"
                        : "来源待核对"}
                  </span>
                )}
              </div>
            </div>

            <div className="font-mono-num shrink-0 text-right">
              {price > 0 && <div className="text-lg font-bold text-ink1">{fmtPrice(price)}</div>}
              <div
                className={`text-xs font-bold ${pctChg > 0 ? "text-up" : pctChg < 0 ? "text-down" : "text-ink2"}`}
              >
                {fmtPct(pctChg)}
              </div>
            </div>
          </div>

          <div className="mt-2 flex items-start gap-2 text-xs leading-5 text-ink1">
            <SetupBadge setup={setup} />
            <p className="min-w-0 break-words">{setup.reason}</p>
          </div>
          <p className="mt-2 text-[13px] leading-relaxed text-ink2">
            {formatIntelText(effectivePick.conviction_summary)}
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-hairline pt-3">
            <button
              type="button"
              disabled={actingKey === `${effectivePick.pick_id}:ADD_RESEARCH_POOL`}
              onClick={() => onPickAction(effectivePick, "ADD_RESEARCH_POOL")}
              className="inline-flex items-center gap-1.5 rounded-[5px] bg-optic px-3 py-1.5 text-xs font-bold text-[var(--control-ink)] transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              <FolderPlus className="h-3.5 w-3.5" />
              加入作战池观察
            </button>
            <button
              type="button"
              disabled={actingKey === `${effectivePick.pick_id}:ADD_WATCHLIST`}
              onClick={() => onPickAction(effectivePick, "ADD_WATCHLIST")}
              className="inline-flex items-center gap-1.5 rounded-[5px] border border-gold/45 bg-gold/10 px-3 py-1.5 text-xs font-semibold text-gold transition-colors hover:bg-gold hover:text-[var(--gold-ink)] disabled:opacity-50"
            >
              <Star className="h-3.5 w-3.5" />
              加自选
            </button>
            <button
              type="button"
              onClick={() => onInspectStock(effectivePick.symbol, picksQueue)}
              className="inline-flex items-center gap-1.5 rounded-[5px] border border-optic/45 bg-optic/10 px-3 py-1.5 text-xs font-semibold text-optic transition-colors hover:bg-optic hover:text-[var(--control-ink)]"
            >
              <LineChart className="h-3.5 w-3.5" />
              个股详情
            </button>
            <FollowToggleButton
              className="!rounded-[5px]"
              targetType="STOCK"
              targetKey={effectivePick.symbol}
              targetName={effectivePick.name}
              size="sm"
            />
            <button
              type="button"
              onClick={() => onJumpWatchChart(effectivePick.symbol)}
              className="inline-flex items-center gap-1.5 rounded-[5px] border border-hairline bg-subtle px-3 py-1.5 text-xs font-semibold text-ink1 transition-colors hover:border-optic"
            >
              <ExternalLink className="h-3.5 w-3.5 text-optic" />
              全屏盯盘
            </button>
            {complete && price > 0 && (
              <TacticalLaunch
                symbol={effectivePick.symbol}
                sourceLabel="参谋点位"
                levels={{
                  low: effectivePick.strike_low, high: effectivePick.strike_high,
                  stop: effectivePick.stop_price, target: effectivePick.target_price,
                }}
              />
            )}
            <button
              type="button"
              onClick={() => onAskFocusedStock(effectivePick.symbol, effectivePick.name)}
              className="inline-flex items-center gap-1.5 rounded-[5px] border border-optic/45 bg-optic/10 px-3 py-1.5 text-xs font-semibold text-optic transition-colors hover:bg-optic hover:text-[var(--control-ink)]"
            >
              <MessageSquare className="h-3.5 w-3.5" />
              追问参谋
            </button>
            <DismissPick
              key={effectivePick.pick_id}
              busy={actingKey === effectivePick.pick_id + ":DISMISS"}
              dismiss={() => onPickAction(effectivePick, "DISMISS")}
            />
          </div>
        </div>

        {/* 2. Price Ruler + Compact Metric Strip + Context Links */}
        <div className="space-y-3 rounded-[var(--desk-round)] border border-hairline bg-panel p-4">
          <PickObservations key={effectivePick.pick_id} pick={effectivePick} verdict={stockVerdict} />
          {complete && price > 0 ? (
            <PriceRulerBar
              priceLabel="入选价"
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
            <p className="text-xs text-ink2">价位依据不完整，暂不显示区间。</p>
          )}

          <div className="font-mono-num grid grid-cols-3 gap-2 text-xs sm:grid-cols-6">
            <div className={metricCell}>
              <div className="text-[10px] text-ink2">5日线</div>
              <div className="mt-0.5 font-semibold text-ink1">{ma5 > 0 ? fmtPrice(ma5) : "--"}</div>
            </div>
            <div className={metricCell}>
              <div className="text-[10px] text-ink2">10日线</div>
              <div className="mt-0.5 font-semibold text-ink1">{ma10 > 0 ? fmtPrice(ma10) : "--"}</div>
            </div>
            <div className={metricCell}>
              <div className="text-[10px] text-ink2">筹码峰</div>
              <div className="mt-0.5 font-semibold text-ink1">{peakChip > 0 ? fmtPrice(peakChip) : "--"}</div>
            </div>
            <div className={metricCell}>
              <div className="text-[10px] text-ink2">板块涨停</div>
              <div className="mt-0.5 font-semibold text-up">
                {Number.isFinite(secZt) ? secZt + " 家" : "—"}
              </div>
            </div>
            <div className={metricCell}>
              <div className="text-[10px] text-ink2">拥挤度</div>
              <div className={`mt-0.5 font-semibold ${crowdScore >= 75 ? "text-purpleWarn" : "text-ink1"}`}>
                {Number.isFinite(crowdScore) ? crowdScore + " 分" : "—"}
              </div>
            </div>
            <div className={metricCell}>
              <div className="text-[10px] text-ink2">异动余量</div>
              <div className={`mt-0.5 font-semibold ${anomalyRoom <= 20 ? "text-purpleWarn" : "text-ink1"}`}>
                {Number.isFinite(anomalyRoom) ? anomalyRoom + "%" : "—"}
              </div>
            </div>
          </div>

          {(effectiveCatalyst || effectivePick.atlas_track_key) && (
            <div className="flex flex-wrap items-center justify-between gap-2 pt-2.5 text-[11px]">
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
                    className="inline-flex items-center gap-1 rounded-[5px] border border-gold/40 bg-gold/10 px-2 py-0.5 font-semibold text-gold hover:bg-gold hover:text-[var(--gold-ink)]"
                  >
                    <Compass className="h-3 w-3" />
                    产业全景
                  </Link>
                )}
                <Link
                  href="/theme"
                  className="inline-flex items-center gap-1 rounded-[5px] border border-hairline bg-subtle px-2 py-0.5 font-semibold text-ink1 hover:border-optic"
                >
                  <ExternalLink className="h-3 w-3" />
                  题材异动
                </Link>
              </div>
            </div>
          )}
        </div>

        {/* 3. Side-by-Side Bullish vs Risk Counterpoints */}
        <div className="grid grid-cols-1 gap-[var(--desk-gap)] md:grid-cols-2">
          <div className="rounded-[var(--desk-round)] border border-hairline bg-panel p-4">
            <div className="mb-2.5 flex items-center gap-1.5 text-xs font-bold text-up">
              <CheckCircle2 className="h-4 w-4" />
              看好理由
            </div>
            {effectivePick.bull_points.length === 0 ? (
              <p className="text-xs text-ink2">还没有独立的支持证据，可向参谋追问。</p>
            ) : (
              <ul className="space-y-2.5 text-xs">
                {effectivePick.bull_points.map((bp, idx) => (
                  <li key={idx} className="space-y-1">
                    <div className="font-semibold text-ink1">{bp.label}</div>
                    <div className="mt-0.5 text-[11.5px] leading-relaxed text-ink2">
                      {formatIntelText(bp.detail)}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="rounded-[var(--desk-round)] border border-hairline bg-purpleWarn/10 p-4">
            <div className="mb-2.5 flex items-center gap-1.5 text-xs font-bold text-purpleWarn">
              <AlertTriangle className="h-4 w-4" />
              风险提示
            </div>
            {effectivePick.risk_counterpoints.length === 0 ? (
              <p className="text-xs leading-relaxed text-ink2">这次研判没有单列风险，请继续核对失效条件。</p>
            ) : (
              <ul className="space-y-2 text-xs leading-relaxed text-ink1">
                {effectivePick.risk_counterpoints.map((rp, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-purpleWarn" />
                    <span>{formatIntelText(rp)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
        <PickSources verdict={stockVerdict} />
      </div>
    </section>
  );
}
