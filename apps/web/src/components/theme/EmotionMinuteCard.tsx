"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, ChevronDown, ChevronUp, EyeOff, Lock } from "lucide-react";
import {
  emotionMinuteQueryKey,
  fetchEmotionMinute,
  type EmotionMinutePoint,
  type EmotionMinuteResponse,
} from "@/lib/liveEnrichmentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { buildTradingMinuteSeries, parseTradingMinuteSlot } from "./emotionMinuteChart";

interface Props {
  tradeDate?: string | null;
  defaultOpen?: boolean;
}

const CHART_W = 580;
const CHART_H = 82;
const PAD_X = 6;
const PAD_Y = 8;

function shortClock(raw: string): string {
  const s = String(raw || "").trim();
  return s.length >= 5 ? s.slice(0, 5) : s;
}

function fmtOptNum(v: number | null | undefined, digits = 0): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  return digits > 0 ? v.toFixed(digits) : String(v);
}

export function EmotionMinuteCard({ tradeDate, defaultOpen = true }: Props) {
  const queryClient = useQueryClient();
  const privacyBlocked = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const accessToken = useAuthStore((s) => (privacyBlocked ? null : s.accessToken));
  const authUser = useAuthStore((s) => (privacyBlocked ? null : s.authUser));
  const owner = authUser?.user_id ?? null;
  const isLoggedIn = Boolean(accessToken || authUser);
  const requestedDate = tradeDate?.trim() || null;
  const canFetch = !privacyBlocked && isLoggedIn;

  const [open, setOpen] = useState(defaultOpen);

  useEffect(() => {
    if (privacyBlocked) {
      void queryClient.cancelQueries({ queryKey: ["market", "emotion-minute"] });
    }
  }, [privacyBlocked, queryClient]);

  const query = useQuery<EmotionMinuteResponse, Error>({
    queryKey: emotionMinuteQueryKey(requestedDate, owner),
    queryFn: ({ signal }) => fetchEmotionMinute({ token: accessToken, tradeDate: requestedDate, signal }),
    enabled: canFetch,
    staleTime: 45_000,
    refetchInterval: !requestedDate && canFetch ? 60_000 : false,
    refetchIntervalInBackground: false,
    retry: false,
    refetchOnWindowFocus: false,
  });

  const matchedData = useMemo(() => {
    if (!query.data || privacyBlocked) return null;
    if (requestedDate && query.data.trade_date !== requestedDate) return null;
    return query.data;
  }, [query.data, requestedDate, privacyBlocked]);

  const points: EmotionMinutePoint[] = useMemo(() => {
    const raw = matchedData?.points;
    if (!Array.isArray(raw)) return [];
    return raw.filter((p) => p && typeof p.time === "string" && parseTradingMinuteSlot(p.time) !== null);
  }, [matchedData]);

  const latest = points.length > 0 ? points[points.length - 1] : null;

  const chart = useMemo(() => {
    if (points.length === 0) return null;
    const nums = points
      .flatMap((p) => [p.zt_count, p.dt_count])
      .filter((v): v is number => typeof v === "number" && Number.isFinite(v));
    const countMax = Math.max(10, ...nums);
    return {
      score: buildTradingMinuteSeries(points, (p) => p.score, 0, 100, CHART_W, CHART_H, PAD_X, PAD_Y),
      zt: buildTradingMinuteSeries(points, (p) => p.zt_count, 0, countMax, CHART_W, CHART_H, PAD_X, PAD_Y),
      dt: buildTradingMinuteSeries(points, (p) => p.dt_count, 0, countMax, CHART_W, CHART_H, PAD_X, PAD_Y),
      midY: PAD_Y + (CHART_H - PAD_Y * 2) * 0.5,
      startTime: shortClock(points[0].time),
      endTime: shortClock(points[points.length - 1].time),
    };
  }, [points]);

  if (privacyBlocked) {
    return (
      <section
        data-testid="emotion-minute-privacy"
        aria-label="盘中情绪分时"
        className="flex h-8 min-w-0 shrink-0 items-center gap-1.5 border-b border-hairline bg-panel px-2.5 text-[11px] text-ink2"
      >
        <EyeOff className="h-3.5 w-3.5 shrink-0 text-gold" />
        <span className="truncate">盘中情绪分时 · 隐私遮挡模式已开启</span>
      </section>
    );
  }

  if (!isLoggedIn) {
    return (
      <section
        data-testid="emotion-minute-guest"
        aria-label="盘中情绪分时"
        className="flex h-8 min-w-0 shrink-0 items-center gap-1.5 border-b border-hairline bg-panel px-2.5 text-[11px] text-ink2"
      >
        <Lock className="h-3.5 w-3.5 shrink-0 text-ink2" />
        <span className="truncate">盘中情绪分时 · 登录后可查看分钟级情绪走势</span>
      </section>
    );
  }

  const displayDate = matchedData?.trade_date || requestedDate;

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
          {displayDate && (
            <span data-testid="emotion-minute-date" className="font-mono-num shrink-0 text-[11px] text-ink2">
              {displayDate}
            </span>
          )}
          {latest ? (
            <div className="font-mono-num flex shrink-0 items-center gap-2 text-[11px]">
              <span className="text-gold">
                温度 <b>{fmtOptNum(latest.score, 1)}</b>
              </span>
              <span className="text-up">
                涨停 <b>{fmtOptNum(latest.zt_count)}</b>
              </span>
              <span className="text-down">
                跌停 <b>{fmtOptNum(latest.dt_count)}</b>
              </span>
              <span className="hidden text-ink2 md:inline">
                涨/跌 {fmtOptNum(latest.up_count)}/{fmtOptNum(latest.down_count)}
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
                {chart.score.paths.map((d, i) => (
                  <path key={`s-${i}`} data-series="score" d={d} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" className="text-gold" />
                ))}
                {chart.zt.paths.map((d, i) => (
                  <path key={`z-${i}`} data-series="zt" d={d} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" className="text-up" />
                ))}
                {chart.dt.paths.map((d, i) => (
                  <path key={`d-${i}`} data-series="dt" d={d} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" className="text-down" />
                ))}
                {chart.score.dots.map((pt, i) => (
                  <circle key={`sd-${i}`} cx={pt.x.toFixed(1)} cy={pt.y.toFixed(1)} r="2.6" fill="currentColor" className="text-gold" />
                ))}
                {chart.zt.dots.map((pt, i) => (
                  <circle key={`zd-${i}`} cx={pt.x.toFixed(1)} cy={pt.y.toFixed(1)} r="2.4" fill="currentColor" className="text-up" />
                ))}
                {chart.dt.dots.map((pt, i) => (
                  <circle key={`dd-${i}`} cx={pt.x.toFixed(1)} cy={pt.y.toFixed(1)} r="2.2" fill="currentColor" className="text-down" />
                ))}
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
