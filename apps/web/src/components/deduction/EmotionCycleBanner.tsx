"use client";

import { modelCap, reviewMetric } from "@/lib/reviewMetric";
import { useState } from "react";
import { Activity, ChevronDown, ChevronUp, Flame, Gauge, ShieldAlert, TrendingDown, TrendingUp } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { EmotionCycleBar, EmotionHeaderData, EmotionStageKey } from "@/types/terminal";
import { EmotionLifelineChart } from "./EmotionLifelineChart";

function stageBadgeClass(key: EmotionStageKey, active: boolean): string {
  if (!active) return "border-hairline bg-subtle/60 text-ink2";
  if (key === "climax") return "border-up/70 bg-up/20 text-up font-bold shadow-sm";
  if (key === "ferment") return "border-up/50 bg-up/15 text-up font-bold";
  if (key === "start") return "border-gold/60 bg-gold/15 text-gold font-bold";
  if (key === "diverge") return "border-optic/60 bg-optic/15 text-optic font-bold";
  if (key === "ebb") return "border-down/60 bg-down/15 text-down font-bold";
  return "border-down/80 bg-down/20 text-down font-bold";
}

function stageBarColor(key: EmotionStageKey, isSelected: boolean): string {
  const ring = isSelected ? "ring-2 ring-optic ring-offset-1 ring-offset-panel" : "";
  if (key === "unknown") return `bg-subtle ${ring}`;
  if (key === "climax") return `bg-up ${ring}`;
  if (key === "ferment") return `bg-up/75 ${ring}`;
  if (key === "start") return `bg-gold/85 ${ring}`;
  if (key === "diverge") return `bg-optic/80 ${ring}`;
  if (key === "ebb") return `bg-down/75 ${ring}`;
  return `bg-down ${ring}`;
}

function feelPillClass(feel: string): string {
  if (feel.includes("涨多")) return "border-up/50 bg-up/15 text-up";
  if (feel.includes("持平")) return "border-gold/50 bg-gold/15 text-gold";
  if (feel.includes("不足")) return "border-optic/50 bg-optic/15 text-optic";
  return "border-down/60 bg-down/15 text-down";
}

interface EmotionCycleBannerProps {
  data: EmotionHeaderData;
  selectedIso: string;
  onSelectDate: (iso: string) => void;
  compact?: boolean;
}

/**
 * Permanent Top Strip of the Left Review Screen (~155px, or sleek 38px compact strip on wide graph tabs):
 * - 6-Stage A-Share Emotion Cycle Coordinate + Temperature + Position Cap
 * - Veteran 1-Liner Verdict + 6 Tactile Market Feel Metrics
 * - Interactive 15-Day Mini Emotion Cycle Bars (Click Any Bar to Jump Review Date)
 */
export function EmotionCycleBanner({
  data,
  selectedIso,
  onSelectDate,
  compact = false,
}: EmotionCycleBannerProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const [hoverBar, setHoverBar] = useState<EmotionCycleBar | null>(null);
  const [showLifeline, setShowLifeline] = useState(false);
  const [expandedInCompact, setExpandedInCompact] = useState(false);
  const pm = data.pulse_metrics;
  const bars = data.cycle_15d;

  const amtWan = reviewMetric(pm.turnover_yi, 2, "万亿", false, 10000);
  const amtDiffTxt = reviewMetric(pm.turnover_diff_yi, 0, "亿", true);

  const displayBar = hoverBar ?? bars.find((b) => b.iso === selectedIso) ?? bars[bars.length - 1] ?? null;

  if (compact && !expandedInCompact) {
    return (
      <div className="mood-banner-surface flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline px-3.5 py-1.5 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-1 font-bold text-ink1">
            <Gauge className="h-3.5 w-3.5 text-optic" />
            {data.stage_label}
          </span>
          <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[10.5px] font-bold text-ink1">
            {reviewMetric(data.temperature, 0, "°")}
          </span>
          <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${feelPillClass(pm.feel_tag)}`}>
            {pm.feel_tag}
          </span>
          <span className="font-mono-num hidden text-[10.5px] text-ink2 sm:inline">
            涨停 <b className="text-up">{reviewMetric(pm.zt_count)}</b> / 跌停 <b className="text-down">{reviewMetric(pm.dt_count)}</b> · 成交{" "}
            <b className="text-ink1">{amtWan}</b>（{amtDiffTxt}）
          </span>
          <span className="hidden text-[10.5px] text-gold xl:inline">· {data.inflection_tag}</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="font-mono-num rounded border border-gold/45 bg-gold/10 px-1.5 py-0.5 text-[10.5px] font-bold text-gold">
            {modelCap(data.position_cap_pct)}
          </span>
          <button
            type="button"
            onClick={() => setExpandedInCompact(true)}
            className="flex items-center gap-0.5 rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] font-medium text-ink2 hover:border-optic/50 hover:text-ink1"
          >
            展开情绪条
            <ChevronDown className="h-3 w-3" />
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="mood-banner-surface shrink-0 border-b border-hairline px-3.5 py-2.5 text-xs">
      {/* Row 1: 6-Stage Coordinate Axis + Inflection + Position Cap */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="flex items-center gap-1 font-bold text-ink1">
            <Gauge className="h-3.5 w-3.5 text-optic" />
            情绪周期
          </span>

          <div className="flex items-center gap-0.5">
            {data.stages.map((st, idx) => {
              const active = st.key === data.stage_key;
              return (
                <div key={st.key} className="flex items-center">
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[10.5px] leading-none transition-colors ${stageBadgeClass(
                      st.key,
                      active
                    )}`}
                  >
                    {st.label}
                  </span>
                  {idx < data.stages.length - 1 && (
                    <span className="mx-0.5 text-[9px] text-ink2/50">›</span>
                  )}
                </div>
              );
            })}
          </div>

          <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[11px] font-bold text-ink1">
            {reviewMetric(data.temperature, 0, "°")}
          </span>
          <span className={`rounded border px-1.5 py-0.5 text-[10.5px] font-semibold ${feelPillClass(pm.feel_tag)}`}>
            {pm.feel_tag}
          </span>
          <span className="hidden text-[11px] font-medium text-gold xl:inline">
            · {data.inflection_tag}
          </span>
        </div>

        <div className="flex items-center gap-2">
          {compact && (
            <button
              type="button"
              onClick={() => setExpandedInCompact(false)}
              className="flex items-center gap-0.5 rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] font-medium text-ink2 hover:border-optic/50 hover:text-ink1"
            >
              收起情绪条
              <ChevronUp className="h-3 w-3" />
            </button>
          )}
          <button
            type="button"
            onClick={() => setShowLifeline((v) => !v)}
            className={`flex items-center gap-1 rounded-md border px-2 py-0.5 text-[10.5px] font-semibold transition-colors ${
              showLifeline
                ? "border-optic bg-optic/15 text-optic"
                : "border-hairline bg-subtle text-ink1 hover:border-optic/60 hover:text-optic"
            }`}
          >
            <Activity className="h-3 w-3" />
            {showLifeline ? "收起生命线全图" : "展开情绪生命线全图"}
          </button>
          <span className="font-mono-num rounded border border-gold/45 bg-gold/10 px-2 py-0.5 text-[11px] font-bold text-gold">
            {modelCap(data.position_cap_pct)}
          </span>
        </div>
      </div>

      {/* Row 2: Left = Veteran One-Liner + 6 Tactile Feel Cards | Right = Clickable 15-Day Emotion Mini Bars */}
      <div className="mt-2 grid grid-cols-1 gap-2.5 xl:grid-cols-12">
        {/* Left 8 cols: One-liner + 6 compact feel tiles */}
        <div className="flex flex-col justify-between gap-2 xl:col-span-8">
          <div className="flex items-start gap-2 rounded-md border border-optic/25 bg-optic/5 px-2.5 py-1.5 text-[11.5px] leading-snug text-ink1">
            <Flame className="mt-0.5 h-3.5 w-3.5 shrink-0 text-up" />
            <span>{data.one_liner}</span>
          </div>

          <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3 lg:grid-cols-6">
            {/* Tile 1: Breadth */}
            <div className="rounded-md border border-hairline bg-subtle/60 px-2 py-1">
              <div className="text-[9.5px] text-ink2">红绿盘比</div>
              <div className="font-mono-num mt-0.5 flex items-baseline gap-1 text-[11px] font-bold">
                <span className="text-up">{reviewMetric(pm.up_count)}</span>
                <span className="text-[9.5px] text-ink2">/</span>
                <span className="text-down">{reviewMetric(pm.down_count)}</span>
              </div>
              <div className="font-mono-num text-[9.5px] text-ink2">红盘 {reviewMetric(pm.red_ratio_pct, 0, "%")}</div>
            </div>

            {/* Tile 2: Turnover + Diff */}
            <div className="rounded-md border border-hairline bg-subtle/60 px-2 py-1">
              <div className="text-[9.5px] text-ink2">两市量能</div>
              <div className="font-mono-num mt-0.5 text-[11px] font-bold text-ink1">{amtWan}</div>
              <div
                className={`font-mono-num text-[9.5px] font-semibold ${
                  pm.turnover_diff_yi != null && pm.turnover_diff_yi >= 0 ? "text-up" : "text-down"
                }`}
              >
                较昨 {amtDiffTxt}
              </div>
            </div>

            {/* Tile 3: Limit-Up / Break Rate / Limit-Down */}
            <div className="rounded-md border border-hairline bg-subtle/60 px-2 py-1">
              <div className="text-[9.5px] text-ink2">涨跌停 / 炸板率</div>
              <div className="font-mono-num mt-0.5 flex items-baseline gap-1 text-[11px] font-bold">
                <span className="text-up">{reviewMetric(pm.zt_count)}</span>
                <span className="text-[9.5px] text-ink2">/</span>
                <span className="text-down">{reviewMetric(pm.dt_count)}</span>
              </div>
              <div
                className={`font-mono-num text-[9.5px] ${
                  pm.break_rate_pct != null && pm.break_rate_pct >= 35 ? "font-semibold text-down" : "text-ink2"
                }`}
              >
                炸板率 {reviewMetric(pm.break_rate_pct, 1, "%")}
              </div>
            </div>

            {/* Tile 4: Yesterday Limit-Up Premium */}
            <div className="rounded-md border border-hairline bg-subtle/60 px-2 py-1">
              <div className="text-[9.5px] text-ink2">昨日涨停溢价</div>
              <div
                className={`font-mono-num mt-0.5 text-[11px] font-bold ${
                  pm.yes_zt_avg_pct != null && pm.yes_zt_avg_pct >= 0 ? "text-up" : "text-down"
                }`}
              >
                {reviewMetric(pm.yes_zt_avg_pct, 2, "%", true)}
              </div>
              <div className="font-mono-num text-[9.5px] text-ink2">
                红盘率 {reviewMetric(pm.yes_zt_red_rate, 0, "%")}
              </div>
            </div>

            {/* Tile 5: Promotion Rate */}
            <div className="rounded-md border border-hairline bg-subtle/60 px-2 py-1">
              <div className="text-[9.5px] text-ink2">接力晋级率</div>
              <div className="font-mono-num mt-0.5 text-[11px] font-bold text-gold">
                {reviewMetric(pm.l2_up_rate, 0, "%")}
                <span className="ml-1 text-[9.5px] font-normal text-ink2">({reviewMetric(pm.max_board, 0, "板")})</span>
              </div>
              <div className="font-mono-num text-[9.5px] text-ink2">1进2 {reviewMetric(pm.l1_to_2_rate, 0, "%")}</div>
            </div>

            {/* Tile 6: Big Noodle & One-Word */}
            <div className="rounded-md border border-hairline bg-subtle/60 px-2 py-1">
              <div className="flex items-center gap-0.5 text-[9.5px] text-ink2">
                {pm.big_noodle_count != null && pm.big_noodle_count >= 15 ? (
                  <ShieldAlert className="h-2.5 w-2.5 text-down" />
                ) : pm.one_word_count != null && pm.one_word_count >= 6 ? (
                  <TrendingUp className="h-2.5 w-2.5 text-up" />
                ) : (
                  <TrendingDown className="h-2.5 w-2.5 text-ink2" />
                )}
                大面 / 一字抢筹
              </div>
              <div className="font-mono-num mt-0.5 flex items-baseline gap-1 text-[11px] font-bold">
                <span className={pm.big_noodle_count != null && pm.big_noodle_count >= 15 ? "text-down" : "text-ink1"}>
                  {reviewMetric(pm.big_noodle_count, 0, "面")}
                </span>
                <span className="text-[9.5px] text-ink2">·</span>
                <span className="text-up">{reviewMetric(pm.one_word_count, 0, "一字")}</span>
              </div>
              <div className="font-mono-num text-[9.5px] text-ink2">封单 {reviewMetric(pm.one_word_yi, 1, "亿")}</div>
            </div>
          </div>
        </div>

        {/* Right 4 cols: Interactive 15-Day Emotion Cycle Bar Strip */}
        <div className="flex flex-col justify-between rounded-md border border-hairline bg-subtle/40 px-2.5 py-1.5 xl:col-span-4">
          <div className="flex items-center justify-between text-[10px]">
            <span className="font-semibold text-ink1">近{bars.length}日情绪周期（点击切日）</span>
            {displayBar && (
              <span className="font-mono-num text-ink2">
                {displayBar.mmdd}{" "}
                <b className="text-ink1">{displayBar.stage_label}</b>{" "}
                {reviewMetric(displayBar.temp, 0, "°")} · {reviewMetric(displayBar.zt_count)}涨/{reviewMetric(displayBar.dt_count)}跌 · {reviewMetric(displayBar.max_board, 0, "板")}
              </span>
            )}
          </div>

          <div
            className="mt-1.5 flex h-[54px] items-end gap-1"
            onMouseLeave={() => setHoverBar(null)}
          >
            {bars.length === 0 ? (
              <div className="flex h-full w-full items-center justify-center text-[10px] text-ink2">
                暂无近15日情绪走势数据
              </div>
            ) : (
              bars.map((bar) => {
                const isSel = bar.iso === selectedIso;
                const heightPct = Math.max(14, Math.min(100, bar.temp ?? 0));
                return (
                  <button
                    key={bar.iso}
                    type="button"
                    onMouseEnter={() => setHoverBar(bar)}
                    onClick={() => onSelectDate(bar.iso)}
                    title={`${bar.iso} ${bar.stage_label}(${reviewMetric(bar.temp, 0, "°")}) 涨停${reviewMetric(bar.zt_count)}/跌停${reviewMetric(bar.dt_count)}/最高${reviewMetric(bar.max_board, 0, "板")}`}
                    className="group flex h-full flex-1 flex-col items-center justify-end gap-0.5"
                  >
                    <span className="font-mono-num text-[8.5px] leading-none text-ink2 opacity-75 group-hover:text-ink1 group-hover:opacity-100">
                      {bar.max_board != null && bar.max_board > 0 ? `${reviewMetric(bar.max_board)}` : ""}
                    </span>
                    <div
                      style={{ height: `${heightPct}%` }}
                      className={`w-full min-w-[6px] rounded-t-sm transition-all group-hover:brightness-125 ${stageBarColor(
                        bar.stage_key,
                        isSel
                      )}`}
                    />
                  </button>
                );
              })
            )}
          </div>

          <div className="font-mono-num mt-1 flex items-center justify-between text-[9px] text-ink2/80">
            <span>{bars[0]?.mmdd ?? ""}</span>
            <span className="flex items-center gap-2 font-sans">
              <span className="inline-flex items-center gap-0.5">
                <i className="inline-block h-1.5 w-1.5 rounded-full bg-up" />
                高潮/发酵
              </span>
              <span className="inline-flex items-center gap-0.5">
                <i className="inline-block h-1.5 w-1.5 rounded-full bg-gold" />
                启动
              </span>
              <span className="inline-flex items-center gap-0.5">
                <i className="inline-block h-1.5 w-1.5 rounded-full bg-optic" />
                分歧
              </span>
              <span className="inline-flex items-center gap-0.5">
                <i className="inline-block h-1.5 w-1.5 rounded-full bg-down" />
                退潮/冰点
              </span>
            </span>
            <span>{bars[bars.length - 1]?.mmdd ?? ""}</span>
          </div>
        </div>
      </div>

      {/* Expandable One-Chart #3: Multi-Axis Panoramic Emotion Lifeline */}
      {showLifeline && bars.length > 0 && (
        <EmotionLifelineChart
          bars={bars}
          selectedIso={selectedIso}
          opticTheme={opticTheme}
          onSelectDate={onSelectDate}
        />
      )}
    </div>
  );
}
