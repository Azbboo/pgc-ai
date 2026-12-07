"use client";

import { useEffect, useState } from "react";
import type { ApiUsQuoteBundleResponse } from "@pgc-ai/api-contract";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { extractEtClockHHMM } from "@/lib/klineHelpers";
import { usApi } from "@/lib/usApi";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";

const INDEX_SYMBOLS = ["SPY", "QQQ", "IWM", "VIX"] as const;

export function TopBarUsIndexStrip() {
  const usTicks = useRealtimeTickStore((s) => s.usTicks);
  const setUsSelectedSymbol = useTerminalStore((s) => s.setUsSelectedSymbol);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const [seedQuotes, setSeedQuotes] = useState<Record<string, ApiUsQuoteBundleResponse>>({});

  useEffect(() => {
    let alive = true;
    Promise.allSettled(INDEX_SYMBOLS.map((sym) => usApi.quote(sym, "day", 10))).then((results) => {
      if (!alive) return;
      const next: Record<string, ApiUsQuoteBundleResponse> = {};
      results.forEach((res, idx) => {
        if (res.status === "fulfilled" && res.value) {
          next[INDEX_SYMBOLS[idx]] = res.value;
        }
      });
      if (Object.keys(next).length > 0) {
        setSeedQuotes(next);
      }
    });
    return () => {
      alive = false;
    };
  }, []);

  return (
    <div className="hidden items-center gap-2 border-l border-hairline pl-2 text-[11px] xl:flex">
      {INDEX_SYMBOLS.map((sym) => {
        const tickQ = usTicks[sym];
        const seedQ = seedQuotes[sym];
        const q = tickQ ?? seedQ;
        const available = Boolean(q && q.source_mode !== "unavailable" && q.price > 0);
        const priceStr = available && q ? fmtPrice(q.price) : "--";
        const pctVal = available ? q?.pct_chg : undefined;
        const isUp = (pctVal ?? 0) >= 0;
        const canSelect = sym !== "VIX";
        const isSecondary = sym === "IWM" || sym === "VIX";
        return (
          <button
            key={sym}
            type="button"
            disabled={!canSelect}
            onClick={() => {
              if (!canSelect) return;
              setUsSelectedSymbol(sym);
              setActiveView("us_options");
            }}
            className={`${isSecondary ? "hidden min-[1380px]:flex" : "flex"} items-center gap-1 whitespace-nowrap text-ink2 transition-colors ${
              canSelect ? "hover:text-ink1" : "cursor-default"
            }`}
            title={canSelect ? `点击查看 ${sym} 期权链` : "美股波动率恐慌指数"}
          >
            <span>{sym}</span>
            <b className={`font-mono-num ${available ? (isUp ? "text-up" : "text-down") : "text-ink2"}`}>
              {priceStr} {available && pctVal !== undefined ? fmtPct(pctVal) : ""}
            </b>
          </button>
        );
      })}
    </div>
  );
}

export function TopBarUsSessionPill() {
  const streamMode = useRealtimeTickStore((s) => s.streamMode);
  const setStreamMode = useRealtimeTickStore((s) => s.setStreamMode);
  const usWsConnected = useRealtimeTickStore((s) => s.usWsConnected);
  const usSession = useRealtimeTickStore((s) => s.usSession);
  const usDelayMeta = useRealtimeTickStore((s) => s.usDelayMeta);

  const sessionText = usSession?.session_label_cn || "美股盘段同步中";
  const delayMinutes = usDelayMeta.delayMinutes || 15;
  const delayShort = usDelayMeta.isDelayed ? `${delayMinutes}分延迟` : "实时";
  const delayText = usDelayMeta.isDelayed ? `${delayMinutes}分钟延迟行情` : "实时行情";
  const tooltip = usSession
    ? `美东 ${usSession.et_time_str} (${usSession.timezone_abbr}) · 北京 ${usSession.bjt_time_str} · ${delayText}`
    : `点击切换美股行情推送 / 静默浏览（${delayText}）`;

  return (
    <div className="hidden items-center gap-1 xl:flex">
      <button
        type="button"
        onClick={() => setStreamMode(streamMode === "LIVE" ? "REVIEW" : "LIVE")}
        title={tooltip}
        className="flex shrink-0 items-center gap-1 whitespace-nowrap rounded-md border border-hairline bg-subtle/80 px-1.5 py-1 text-[11px] text-ink2 transition-colors hover:text-ink1"
      >
        <span
          className={`h-1.5 w-1.5 rounded-full ${
            streamMode === "LIVE" && usWsConnected ? "animate-pulse bg-optic" : "bg-ink2/50"
          }`}
        />
        <span>{streamMode === "LIVE" ? sessionText : "静默模式"}</span>
        {usSession?.et_time_str && extractEtClockHHMM(usSession.et_time_str) && (
          <span className="font-mono-num hidden text-[10px] text-ink2/80 2xl:inline">
            ET {extractEtClockHHMM(usSession.et_time_str)}
          </span>
        )}
      </button>
      <span
        title={delayText}
        className={`whitespace-nowrap rounded border px-1.5 py-0.5 text-[10px] font-medium ${
          usDelayMeta.isDelayed
            ? "border-gold/45 bg-gold/10 text-gold"
            : "border-optic/45 bg-optic/10 text-optic"
        }`}
      >
        {delayShort}
      </span>
    </div>
  );
}
