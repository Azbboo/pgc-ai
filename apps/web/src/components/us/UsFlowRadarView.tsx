"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowLeft, Play, Radar, RefreshCw, TrendingDown, TrendingUp } from "lucide-react";
import type { ApiUsFlowEventItem } from "@pgc-ai/api-contract";
import { fmtRatio } from "@/lib/formatters";
import { usApi } from "@/lib/usApi";
import {
  FLOW_TAG_LABELS,
  flowEventToLabDraft,
  mergeAndFilterFlowEvents,
  parseIntegerDteInput,
  type UsFlowFilterState,
  type UsFlowSentimentFilter,
  type UsFlowTagFilter,
} from "@/lib/usLabHelpers";
import { fmtIvPct, fmtIntCount, fmtUsd } from "@/lib/usOptionsHelpers";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { UsFlowFilterBar } from "./UsFlowFilterBar";

function fmtEventTime(ts: string): string {
  if (!ts) return "--";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts.slice(11, 19) || ts.slice(0, 16);
  try {
    return `${d.toLocaleTimeString("zh-CN", {
      timeZone: "Asia/Shanghai",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    })} BJT`;
  } catch {
    return d.toISOString().slice(11, 19);
  }
}

function sentimentLabel(sentiment: string): { text: string; cls: string } {
  const s = sentiment.toUpperCase();
  if (s.includes("BULL")) return { text: "看涨", cls: "bg-up/15 text-up" };
  if (s.includes("BEAR")) return { text: "看跌", cls: "bg-down/15 text-down" };
  return { text: "中性", cls: "bg-subtle text-ink2" };
}

function aggressorLabel(aggressor: string): string {
  if (aggressor === "BUY_ASK") return "主动买盘";
  if (aggressor === "SELL_BID") return "主动卖盘";
  if (aggressor === "MID") return "中间价";
  return "快照增量";
}

export function UsFlowRadarView() {
  const usUniverse = useTerminalStore((s) => s.usUniverse);
  const setUsUniverse = useTerminalStore((s) => s.setUsUniverse);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const setUsSelectedSymbol = useTerminalStore((s) => s.setUsSelectedSymbol);
  const setUsSelectedExpiration = useTerminalStore((s) => s.setUsSelectedExpiration);
  const loadUsLabDraft = useTerminalStore((s) => s.loadUsLabDraft);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const wsFlowEvents = useRealtimeTickStore((s) => s.usFlowEvents);
  const usDelayMeta = useRealtimeTickStore((s) => s.usDelayMeta);

  const [underlying, setUnderlying] = useState("ALL");
  const [minPremium, setMinPremium] = useState(0);
  const [sentiment, setSentiment] = useState<UsFlowSentimentFilter>("ALL");
  const [minDteInput, setMinDteInput] = useState("");
  const [maxDteInput, setMaxDteInput] = useState("");
  const [volGtOiOnly, setVolGtOiOnly] = useState(false);
  const [flowTag, setFlowTag] = useState<UsFlowTagFilter>("ALL");

  const [restEvents, setRestEvents] = useState<ApiUsFlowEventItem[]>([]);
  const [restMeta, setRestMeta] = useState<{
    isDelayed: boolean;
    delayMinutes: number;
    sourceMode?: string;
    unavailableReason?: string | null;
  }>({
    isDelayed: usDelayMeta.isDelayed,
    delayMinutes: usDelayMeta.delayMinutes,
  });
  const [loading, setLoading] = useState(false);
  const [fetchWarning, setFetchWarning] = useState<string | null>(null);

  useEffect(() => {
    if (usUniverse.length > 0) return;
    let alive = true;
    usApi
      .universe()
      .then((items) => {
        if (alive) setUsUniverse(items);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [usUniverse.length, setUsUniverse]);

  const parsedMinDte = parseIntegerDteInput(minDteInput);
  const parsedMaxDte = parseIntegerDteInput(maxDteInput);

  const fetchFlow = useCallback(async () => {
    setLoading(true);
    try {
      const res = await usApi.flow({
        underlying: underlying === "ALL" ? undefined : underlying,
        min_premium: minPremium > 0 ? minPremium : undefined,
        sentiment: sentiment === "ALL" ? undefined : sentiment,
        min_dte: parsedMinDte !== null ? parsedMinDte : undefined,
        max_dte: parsedMaxDte !== null ? parsedMaxDte : undefined,
        vol_gt_oi_only: volGtOiOnly || undefined,
        limit: 120,
      });
      setFetchWarning(null);
      setRestEvents(res.events ?? []);
      setRestMeta({
        isDelayed: Boolean(res.is_delayed ?? usDelayMeta.isDelayed),
        delayMinutes: res.delay_minutes ?? usDelayMeta.delayMinutes ?? 15,
        sourceMode: res.source_mode,
        unavailableReason: res.unavailable_reason ?? null,
      });
    } catch (err) {
      const msg = err instanceof Error && err.message ? err.message : "异动流拉取失败，请检查网络或筛选条件";
      setFetchWarning(msg);
      setRestEvents([]);
      pushToast({ title: "异动流拉取异常", description: msg, tone: "warn" });
    } finally {
      setLoading(false);
    }
  }, [
    underlying,
    minPremium,
    sentiment,
    parsedMinDte,
    parsedMaxDte,
    volGtOiOnly,
    usDelayMeta.isDelayed,
    usDelayMeta.delayMinutes,
    pushToast,
  ]);

  useEffect(() => {
    void fetchFlow();
  }, [fetchFlow]);

  const filterState: UsFlowFilterState = useMemo(
    () => ({
      underlying,
      minPremium,
      sentiment,
      minDte: parsedMinDte !== null && Number.isFinite(parsedMinDte) ? parsedMinDte : null,
      maxDte: parsedMaxDte !== null && Number.isFinite(parsedMaxDte) ? parsedMaxDte : null,
      volGtOiOnly,
      flowTag,
    }),
    [underlying, minPremium, sentiment, parsedMinDte, parsedMaxDte, volGtOiOnly, flowTag]
  );

  const events = useMemo(
    () => mergeAndFilterFlowEvents(wsFlowEvents, restEvents, filterState),
    [wsFlowEvents, restEvents, filterState]
  );

  const universeSymbols = useMemo(() => {
    const syms = usUniverse.map((u) => u.symbol.toUpperCase());
    for (const fallback of ["SPY", "QQQ", "NVDA", "TSLA", "AAPL"]) {
      if (!syms.includes(fallback)) syms.push(fallback);
    }
    return syms;
  }, [usUniverse]);

  const summary = useMemo(() => {
    let totalNotional = 0;
    let bullishCount = 0;
    let bearishCount = 0;
    for (const ev of events) {
      totalNotional += Number.isFinite(ev.notional_usd) ? ev.notional_usd : 0;
      const s = ev.side_sentiment.toUpperCase();
      if (s.includes("BULL")) bullishCount += 1;
      else if (s.includes("BEAR")) bearishCount += 1;
    }
    return { totalNotional, bullishCount, bearishCount };
  }, [events]);

  const isDelayed = restMeta.isDelayed ?? usDelayMeta.isDelayed;
  const delayMins = restMeta.delayMinutes || usDelayMeta.delayMinutes || 15;
  const flowUnavailable = restMeta.sourceMode === "unavailable" && events.length === 0;

  const handleOpenChain = (ev: ApiUsFlowEventItem) => {
    setUsSelectedSymbol(ev.underlying);
    setUsSelectedExpiration(ev.expiration);
    setActiveView("us_options");
  };

  return (
    <div className="flex min-h-[calc(100vh-44px)] flex-col gap-2.5 overflow-hidden bg-app p-3 text-xs lg:h-full lg:min-h-0">
      {/* Header Bar */}
      <div className="panel-card flex shrink-0 flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <Radar className="h-4 w-4 text-up" />
          <h1 className="text-sm font-bold text-ink1">美股期权异动雷达</h1>
          <span
            className={`rounded border px-2 py-0.5 text-[10.5px] font-medium ${
              flowUnavailable
                ? "border-hairline bg-subtle text-ink2"
                : isDelayed
                  ? "border-gold/45 bg-gold/10 text-gold"
                  : "border-optic/45 bg-optic/10 text-optic"
            }`}
          >
            {flowUnavailable
              ? "行情未启用"
              : isDelayed
                ? `${delayMins}分钟延迟行情 · 快照增量`
                : "实时行情"}
          </span>
          <div className="font-mono-num hidden items-center gap-3 text-[11px] text-ink2 md:flex">
            <span>
              命中 <b className="text-ink1">{events.length}</b> 笔
            </span>
            <span>
              名义权利金 <b className="text-gold">{fmtUsd(summary.totalNotional, 0)}</b>
            </span>
            <span className="inline-flex items-center gap-1 text-up">
              <TrendingUp className="h-3 w-3" /> 看涨 {summary.bullishCount}
            </span>
            <span className="inline-flex items-center gap-1 text-down">
              <TrendingDown className="h-3 w-3" /> 看跌 {summary.bearishCount}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => void fetchFlow()}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-1 text-ink1 hover:border-optic disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            刷新流
          </button>
          <Link
            href="/us/options"
            onClick={() => setActiveView("us_options")}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-1 text-ink1 hover:border-optic"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            返回期权工作台
          </Link>
        </div>
      </div>

      <UsFlowFilterBar
        underlying={underlying}
        setUnderlying={setUnderlying}
        universeSymbols={universeSymbols}
        minPremium={minPremium}
        setMinPremium={setMinPremium}
        sentiment={sentiment}
        setSentiment={setSentiment}
        minDteInput={minDteInput}
        setMinDteInput={setMinDteInput}
        maxDteInput={maxDteInput}
        setMaxDteInput={setMaxDteInput}
        volGtOiOnly={volGtOiOnly}
        setVolGtOiOnly={setVolGtOiOnly}
        flowTag={flowTag}
        setFlowTag={setFlowTag}
      />

      {fetchWarning && (
        <div
          role="status"
          className="shrink-0 rounded border border-gold/45 bg-gold/10 px-3 py-1.5 text-[11px] text-gold"
        >
          异动流同步提示：{fetchWarning}
        </div>
      )}

      {/* Dense Flow Table */}
      <div className="panel-card min-h-0 flex-1 overflow-auto">
        {loading && events.length === 0 ? (
          <div className="space-y-2 p-3">
            {Array.from({ length: 8 }).map((_, i) => (
              <div key={i} className="pgc-skeleton h-8 w-full" />
            ))}
          </div>
        ) : events.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center p-6 text-center">
            <Radar className="h-7 w-7 text-ink2/60" />
            <div className="mt-2 text-xs font-semibold text-ink1">
              {flowUnavailable
                ? "美股期权异动暂未启用"
                : "暂无符合筛选条件的期权异动大单"}
            </div>
            <div className="mt-1 text-[11px] text-ink2">
              {restMeta.unavailableReason === "missing_api_key"
                ? "美股期权异动通道暂未开通，当前可先浏览 A 股实盘看盘或切换其他标的分析。"
                : flowUnavailable
                  ? "当前美股实时异动行情暂不可用，请稍后刷新重试。"
                  : "可放宽权利金门槛、剩余天数或切换“全部标的”查看更多异动记录。"}
            </div>
          </div>
        ) : (
          <table className="w-full border-collapse text-[11px]">
            <thead className="sticky top-0 z-10 border-b border-hairline bg-rail text-[10.5px] font-semibold text-ink2">
              <tr>
                <th className="px-2.5 py-2 text-left">时间</th>
                <th className="px-2 py-2 text-left">标的</th>
                <th className="px-2 py-2 text-left">
                  <OptionTermTooltip term="Call" />/<OptionTermTooltip term="Put" />
                </th>
                <th className="px-2 py-2 text-right">行权价</th>
                <th className="px-2 py-2 text-right">
                  到期日 (<OptionTermTooltip term="DTE" />)
                </th>
                <th className="px-2 py-2 text-center">方向</th>
                <th className="px-2 py-2 text-left">
                  形态 (<OptionTermTooltip term="Sweep" />/<OptionTermTooltip term="Block" />)
                </th>
                <th className="px-2 py-2 text-right">张数 @ 成交价</th>
                <th className="px-2 py-2 text-right">名义权利金</th>
                <th className="px-2 py-2 text-right">
                  <OptionTermTooltip term="Bid" />/<OptionTermTooltip term="Ask" />
                </th>
                <th className="px-2 py-2 text-right">
                  <OptionTermTooltip term="IV" />
                </th>
                <th className="px-2 py-2 text-right">
                  <OptionTermTooltip term="Vol" />/<OptionTermTooltip term="OI" />
                </th>
                <th className="px-2.5 py-2 text-center">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {events.map((ev) => {
                const sent = sentimentLabel(ev.side_sentiment);
                const isCall = ev.option_type === "call";
                return (
                  <tr key={ev.event_id} data-flow-row className="transition-colors hover:bg-subtle/50">
                    <td className="font-mono-num px-2.5 py-1.5 text-ink2">{fmtEventTime(ev.ts)}</td>
                    <td className="font-mono-num px-2 py-1.5 font-bold text-ink1">{ev.underlying}</td>
                    <td className="px-2 py-1.5">
                      <span
                        className={`font-mono-num rounded px-1.5 py-0.5 text-[10px] font-bold ${
                          isCall ? "bg-up/15 text-up" : "bg-down/15 text-down"
                        }`}
                      >
                        {isCall ? "Call" : "Put"}
                      </span>
                    </td>
                    <td className="font-mono-num px-2 py-1.5 text-right font-semibold text-ink1">
                      {fmtUsd(ev.strike, ev.strike % 1 === 0 ? 0 : 2)}
                    </td>
                    <td className="font-mono-num px-2 py-1.5 text-right text-ink2">
                      {ev.expiration} ({ev.dte}d)
                    </td>
                    <td className="px-2 py-1.5 text-center">
                      <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${sent.cls}`}>
                        {sent.text}
                      </span>
                    </td>
                    <td className="px-2 py-1.5 text-ink2">
                      <span className="rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink1">
                        {FLOW_TAG_LABELS[ev.flow_tag] || ev.flow_tag}
                      </span>
                      <span className="ml-1 text-[10px] text-ink2">{aggressorLabel(ev.aggressor)}</span>
                    </td>
                    <td className="font-mono-num px-2 py-1.5 text-right text-ink1">
                      {fmtIntCount(ev.size)} @ {fmtUsd(ev.last_price)}
                    </td>
                    <td className="font-mono-num px-2 py-1.5 text-right font-bold text-gold">
                      {fmtUsd(ev.notional_usd, 0)}
                    </td>
                    <td className="font-mono-num px-2 py-1.5 text-right text-ink2">
                      {fmtUsd(ev.bid)} / {fmtUsd(ev.ask)}
                    </td>
                    <td className="font-mono-num px-2 py-1.5 text-right text-optic">
                      {fmtIvPct(ev.iv)}
                    </td>
                    <td
                      className={`font-mono-num px-2 py-1.5 text-right ${
                        ev.vol_gt_oi ? "font-bold text-gold" : "text-ink2"
                      }`}
                    >
                      {fmtIntCount(ev.volume)}/{fmtIntCount(ev.open_interest)} ({fmtRatio(ev.vol_oi_ratio, 1)})
                    </td>
                    <td className="px-2.5 py-1.5 text-center">
                      <div className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => loadUsLabDraft(flowEventToLabDraft(ev))}
                          className="inline-flex items-center gap-0.5 rounded border border-optic/50 bg-optic/10 px-1.5 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                        >
                          <Play className="h-2.5 w-2.5" />
                          进入沙盘
                        </button>
                        <button
                          type="button"
                          onClick={() => handleOpenChain(ev)}
                          className="rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:border-gold/60 hover:text-gold"
                        >
                          查看期权链
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
