"use client";

import { useQueries, useQuery } from "@tanstack/react-query";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { extractEtClockHHMM } from "@/lib/klineHelpers";
import { latestQuote, marketStatus, streamStatus } from "@/components/us/usMarketState";
import { easternStamp } from "@/components/us/usSession";
import { useQuoteClock } from "@/components/us/useQuoteClock";
import { usApi } from "@/lib/usApi";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";

const INDEX_SYMBOLS = ["SPY", "QQQ", "IWM", "VIX"] as const;

export function TopBarUsIndexStrip() {
  const now = useQuoteClock();
  const usTicks = useRealtimeTickStore((s) => s.usTicks);
  const setUsSelectedSymbol = useTerminalStore((s) => s.setUsSelectedSymbol);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const universe = useQuery({ queryKey: ["us", "universe"], queryFn: () => usApi.universe() });
  const visible = INDEX_SYMBOLS.filter(
    (sym) => sym === "VIX" || universe.data?.some((row) => row.symbol === sym && row.enabled !== false)
  );
  const seeds = useQueries({
    queries: visible.map((symbol) => ({
      queryKey: ["us", "quote", symbol, "day"],
      queryFn: () => usApi.quote(symbol, "day", 120),
      retry: false,
    })),
  });

  return (
    <div className="hidden items-center gap-3 pl-2 text-[11px] xl:flex">
      {visible.map((sym, index) => {
        const q = latestQuote(sym, seeds[index].data, usTicks[sym], now).price;
        const available = q !== null;
        const status = marketStatus(q);
        const stamp = easternStamp(q?.timestamp_et) || q?.trade_date || "";
        const priceStr = available && q ? fmtPrice(q.price) : "--";
        const pctVal = available ? q?.pct_chg : undefined;
        const color = !pctVal ? "text-ink2" : pctVal > 0 ? "text-up" : "text-down";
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
            className={`${isSecondary ? "hidden min-[1510px]:flex" : "flex"} items-center gap-1 whitespace-nowrap text-ink2 transition-colors ${
              canSelect ? "hover:text-ink1" : "cursor-default"
            }`}
            title={[canSelect ? `查看 ${sym} 期权链` : "美股波动率恐慌指数", status, stamp]
              .filter(Boolean)
              .join(" · ")}
          >
            <span>{sym}</span>
            {available && status !== "实时行情" && (
              <span className="font-mono-num text-[10px] text-gold">
                {status
                  .replace("历史快照", "快照")
                  .replace("延迟行情", "延迟")
                  .replace(/ 分钟$/, "分")}
              </span>
            )}
            <b className={`font-mono-num ${color}`}>
              {priceStr} {available && pctVal != null && Number.isFinite(pctVal) ? fmtPct(pctVal) : ""}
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
  const now = useQuoteClock();
  const ticks = useRealtimeTickStore((s) => s.usTicks);
  const status = streamStatus(ticks, usWsConnected && streamMode === "LIVE", now);
  const sessionText = usSession?.session_label_cn || "美股盘段同步中";
  const delayShort = streamMode === "LIVE" ? status.label : "已暂停";
  const delayText = "核心标的推送 · " + delayShort + "，各标的以报价时间为准";
  const tooltip = usSession?.et_time_str && usSession.timezone_abbr && usSession.bjt_time_str
    ? `美东 ${usSession.et_time_str} (${usSession.timezone_abbr}) · 北京 ${usSession.bjt_time_str} · ${delayText}`
    : `点击切换美股行情推送 / 静默浏览（${delayText}）`;

  return (
    <div className="hidden items-center gap-1 md:flex">
      <button
        type="button"
        onClick={() => setStreamMode(streamMode === "LIVE" ? "REVIEW" : "LIVE")}
        title={tooltip}
        className="hidden xl:flex shrink-0 items-center gap-1 whitespace-nowrap px-1.5 py-1 text-xs text-ink2 transition-colors hover:text-ink1"
      >
        <span
          className={`h-1.5 w-1.5 rounded-full ${status.fresh ? "animate-pulse bg-optic" : "bg-ink2/50"}`}
        />
        <span>{streamMode === "LIVE" ? sessionText : "静默模式"}</span>
        {usSession?.et_time_str && extractEtClockHHMM(usSession.et_time_str) && (
          <span className="font-mono-num hidden text-[11px] text-ink2/80 min-[1640px]:inline">
            ET {extractEtClockHHMM(usSession.et_time_str)}
          </span>
        )}
      </button>
      <span
        title={delayText}
        className={`font-mono-num whitespace-nowrap rounded-lg border border-transparent px-1.5 py-0.5 text-[10px] font-medium ${
          !status.fresh
            ? "bg-subtle text-ink2"
            : !status.live
              ? "bg-gold/10 text-gold"
              : "bg-optic/10 text-optic"
        }`}
      >
        {delayShort}
      </span>
    </div>
  );
}
