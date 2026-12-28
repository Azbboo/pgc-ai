"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Activity, ChevronDown, ChevronUp } from "lucide-react";
import {
  emotionMinuteQueryKey,
  fetchEmotionMinute,
  type EmotionMinutePoint,
  type EmotionMinuteResponse,
} from "@/lib/liveEnrichmentApi";

interface Props {
  tradeDate?: string | null;
  defaultOpen?: boolean;
}

const CHART_W = 580;
const CHART_H = 82;
const PAD_X = 6;
const PAD_Y = 8;

function buildPolyline(values: number[], minVal: number, maxVal: number): string {
  if (values.length === 0) return "";
  const span = Math.max(1e-6, maxVal - minVal);
  const innerW = CHART_W - PAD_X * 2;
  const innerH = CHART_H - PAD_Y * 2;
  if (values.length === 1) {
    const y = PAD_Y + innerH * (1 - (values[0] - minVal) / span);
    return `${PAD_X.toFixed(1)},${y.toFixed(1)} ${(CHART_W - PAD_X).toFixed(1)},${y.toFixed(1)}`;
  }
  return values
    .map((v, idx) => {
      const x = PAD_X + (idx / (values.length - 1)) * innerW;
      const clamped = Number.isFinite(v) ? v : minVal;
      const y = PAD_Y + innerH * (1 - (clamped - minVal) / span);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

function shortClock(raw: string): string {
  const s = String(raw || "").trim();
  return s.length >= 5 ? s.slice(0, 5) : s;
}

export function EmotionMinuteCard({ tradeDate, defaultOpen = true }: Props) {
  const [open, setOpen] = useState(defaultOpen);

  const query = useQuery<EmotionMinuteResponse, Error>({
    queryKey: emotionMinuteQueryKey(tradeDate),
    queryFn: ({ signal }) => fetchEmotionMinute({ tradeDate, signal }),
    staleTime: 45_000,
    retry: false,
    refetchOnWindowFocus: false,
  });

  const points: EmotionMinutePoint[] = useMemo(() => {
    const raw = query.data?.points;
    if (!Array.isArray(raw)) return [];
    return raw.filter(
      (p) =>
        p &&
        typeof p.time === "string" &&
        Number.isFinite(p.score) &&
        Number.isFinite(p.zt_count) &&
        Number.isFinite(p.dt_count)
    );
  }, [query.data]);

  const latest = points.length > 0 ? points[points.length - 1] : null;

  const chart = useMemo(() => {
    if (points.length === 0) return null;
    const scores = points.map((p) => p.score);
    const zts = points.map((p) => p.zt_count);
    const dts = points.map((p) => p.dt_count);
    const countMax = Math.max(10, ...zts, ...dts);
    return {
      scoreLine: buildPolyline(scores, 0, 100),
      ztLine: buildPolyline(zts, 0, countMax),
      dtLine: buildPolyline(dts, 0, countMax),
      midY: PAD_Y + (CHART_H - PAD_Y * 2) * 0.5,
      startTime: shortClock(points[0].time),
      endTime: shortClock(points[points.length - 1].time),
      countMax,
    };
  }, [points]);

  return (
    <section
      data-testid="emotion-minute-card"
      aria-label="盘中情绪分时"
      className="min-w-0 shrink-0 border-b border-hairline bg-panel px-2.5 py-1.5 text-xs"
    >
      <div className="flex min-w-0 items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5 overflow-x-auto [scrollbar-width:none]">
          <Activity className="h-3.5 w-3.5 shrink-0 text-gold" />
          <span className="shrink-0 font-semibold text-ink1">盘中情绪分时</span>
          {query.data?.trade_date && (
            <span className="font-mono-num hidden shrink-0 text-[11px] text-ink2 sm:inline">
              {query.data.trade_date}
            </span>
          )}
          {latest ? (
            <div className="font-mono-num flex shrink-0 items-center gap-2 text-[11px]">
              <span className="text-gold">
                温度 <b>{latest.score.toFixed(1)}</b>
              </span>
              <span className="text-up">
                涨停 <b>{latest.zt_count}</b>
              </span>
              <span className="text-down">
                跌停 <b>{latest.dt_count}</b>
              </span>
              <span className="hidden text-ink2 md:inline">
                涨/跌 {latest.up_count}/{latest.down_count}
              </span>
            </div>
          ) : (
            <span className="truncate text-[11px] text-ink2">
              {query.isPending ? "载入中…" : "暂无盘中分时点位"}
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          aria-label={open ? "收起情绪分时" : "展开情绪分时"}
          className="inline-flex shrink-0 items-center gap-0.5 rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[11px] text-ink2 hover:text-ink1"
        >
          <span>{open ? "收起" : "展开"}</span>
          {open ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
        </button>
      </div>

      {open && (
        <div className="mt-1.5 min-w-0">
          {chart ? (
            <div className="rounded border border-hairline/70 bg-subtle/40 px-2 py-1">
              <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[10px] text-ink2">
                <div className="flex items-center gap-3">
                  <span className="inline-flex items-center gap-1 text-gold">
                    <span className="inline-block h-0.5 w-3 bg-current" />
                    情绪温度(0-100)
                  </span>
                  <span className="inline-flex items-center gap-1 text-up">
                    <span className="inline-block h-0.5 w-3 bg-current" />
                    涨停家数
                  </span>
                  <span className="inline-flex items-center gap-1 text-down">
                    <span className="inline-block h-0.5 w-3 bg-current" />
                    跌停家数
                  </span>
                </div>
                <span className="font-mono-num">
                  {chart.startTime} — {chart.endTime} · {points.length}点
                </span>
              </div>
              <svg
                viewBox={`0 0 ${CHART_W} ${CHART_H}`}
                preserveAspectRatio="none"
                className="block h-[68px] w-full overflow-visible"
                role="img"
                aria-label="盘中情绪温度与涨跌停家数分钟走势图"
              >
                <line
                  x1={PAD_X}
                  y1={chart.midY}
                  x2={CHART_W - PAD_X}
                  y2={chart.midY}
                  stroke="currentColor"
                  strokeDasharray="3 3"
                  strokeWidth="1"
                  vectorEffect="non-scaling-stroke"
                  className="text-hairline opacity-70"
                />
                <polyline
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  vectorEffect="non-scaling-stroke"
                  points={chart.scoreLine}
                  className="text-gold"
                />
                <polyline
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  vectorEffect="non-scaling-stroke"
                  points={chart.ztLine}
                  className="text-up"
                />
                <polyline
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  vectorEffect="non-scaling-stroke"
                  points={chart.dtLine}
                  className="text-down"
                />
              </svg>
            </div>
          ) : (
            <div
              data-testid="emotion-minute-empty"
              className="rounded border border-hairline/60 bg-subtle/35 px-2.5 py-2 text-center text-[11px] text-ink2"
            >
              {query.isPending
                ? "正在同步盘中分钟级情绪走势…"
                : "暂无盘中分钟情绪分时数据（开盘交易时段自动更新，不虚构模拟曲线）"}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
