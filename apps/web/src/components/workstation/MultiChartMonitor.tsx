"use client";

import { useEffect, useRef, useState } from "react";
import {
  ArrowLeftRight,
  Compass,
  Crown,
  Maximize2,
  Search,
  Star,
} from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { formatKlineStatusBadge, isAshareIntradayWindow } from "@/lib/klineHelpers";
import { useTerminalStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type {
  KlinePeriod,
  KlineRange,
  MarketSearchHit,
  UniversalKlineResponse,
} from "@/types/terminal";
import { DualCompareOverlay } from "./DualCompareOverlay";
import { ProKlineChart } from "./ProKlineChart";

function InlineSymbolPicker({
  onPick,
  placeholder = "换股 代码/拼音",
}: {
  onPick: (symbol: string, name?: string) => void;
  placeholder?: string;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<MarketSearchHit[]>([]);
  const boxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    const t = window.setTimeout(() => {
      api
        .marketSearch(q, 8)
        .then((res) => alive && setHits(res))
        .catch(() => alive && setHits([]));
    }, 90);
    return () => {
      alive = false;
      window.clearTimeout(t);
    };
  }, [open, q]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);

  return (
    <div ref={boxRef} className="relative">
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        className="flex items-center gap-1 rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 transition-colors hover:border-optic/60 hover:text-ink1"
      >
        <Search className="h-2.5 w-2.5" />
        换股
      </button>

      {open && (
        <div
          onClick={(e) => e.stopPropagation()}
          className="glass-surface pgc-pop-in absolute right-0 top-6 z-40 w-60 overflow-hidden rounded-lg border border-line-strong p-1.5 shadow-2xl"
        >
          <input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && hits.length > 0) {
                onPick(hits[0].symbol, hits[0].name);
                setOpen(false);
                setQ("");
              } else if (e.key === "Escape") {
                setOpen(false);
              }
            }}
            placeholder={placeholder}
            className="mb-1 h-7 w-full rounded border border-hairline bg-subtle px-2 text-[11px] text-ink1 outline-none focus:border-optic"
          />
          <div className="max-h-48 divide-y divide-hairline overflow-y-auto text-[11px]">
            {hits.map((h) => (
              <button
                key={h.symbol}
                type="button"
                onClick={() => {
                  onPick(h.symbol, h.name);
                  setOpen(false);
                  setQ("");
                }}
                className="flex w-full items-center justify-between px-2 py-1.5 text-left hover:bg-subtle"
              >
                <span className="truncate font-medium text-ink1">
                  {h.name} <span className="font-mono-num text-[10px] text-ink2">{h.code}</span>
                </span>
                {h.chg !== null && (
                  <span className={`font-mono-num ${h.chg >= 0 ? "text-up" : "text-down"}`}>
                    {fmtPct(h.chg)}
                  </span>
                )}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function MultiChartTile({
  symbol,
  slotLabel,
  period,
  range,
  isActive,
  onFocus,
  onReplace,
  onExpandSingle,
  onDataLoaded,
}: {
  symbol: string;
  slotLabel: string;
  period: KlinePeriod;
  range: KlineRange;
  isActive: boolean;
  onFocus: () => void;
  onReplace: (newSym: string) => void;
  onExpandSingle: () => void;
  onDataLoaded?: (data: UniversalKlineResponse | null) => void;
}) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const showMA = useTerminalStore((s) => s.showMA);
  const subIndicator = useTerminalStore((s) => s.subIndicator);
  const liveTicks = useRealtimeTickStore((s) => s.liveTicks);
  const tickFlash = useRealtimeTickStore((s) => s.tickFlash);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);

  const [kdata, setKdata] = useState<UniversalKlineResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const effectivePeriod: KlinePeriod = period === "intraday" ? "day" : period;

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setKdata(null);
    setLoadError(null);
    api
      .kline(symbol, effectivePeriod, range)
      .then((res) => {
        if (!alive) return;
        setKdata(res);
        setLoadError(null);
        onDataLoaded?.(res);
      })
      .catch((err) => {
        if (!alive) return;
        setKdata(null);
        setLoadError(err instanceof Error && err.message ? err.message : "行情加载失败");
        onDataLoaded?.(null);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [symbol, effectivePeriod, range, onDataLoaded]);

  useEffect(() => {
    let alive = true;
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      if (!isAshareIntradayWindow()) return;
      api
        .kline(symbol, effectivePeriod, range)
        .then((res) => {
          if (!alive) return;
          setKdata(res);
          setLoadError(null);
          onDataLoaded?.(res);
        })
        .catch(() => {});
    }, 30_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [symbol, effectivePeriod, range, onDataLoaded]);

  const sym = (kdata?.symbol || symbol).toUpperCase();
  const statusBadge = kdata ? formatKlineStatusBadge(kdata) : null;
  const tick = liveTicks[sym];
  const flash = tickFlash[sym];
  const livePrice = tick?.price ?? kdata?.quote.price ?? 0;
  const livePct = tick?.pct_chg ?? kdata?.quote.pctChg ?? 0;

  return (
    <div
      onClick={onFocus}
      onContextMenu={(e) => {
        e.preventDefault();
        openStockContextMenu({
          x: e.clientX,
          y: e.clientY,
          symbol: sym,
          name: kdata?.name,
        });
      }}
      className={`panel-card flex min-h-0 flex-col overflow-hidden transition-all ${
        isActive ? "ring-1 ring-optic/75" : "hover:border-line-strong"
      }`}
    >
      {/* Compact Tile Header */}
      <div className="flex shrink-0 items-center justify-between gap-1.5 border-b border-hairline bg-rail/70 px-2.5 py-1.5">
        <div className="flex min-w-0 items-center gap-1.5">
          <span
            className={`shrink-0 rounded px-1 py-0.5 text-[9.5px] font-bold ${
              isActive ? "bg-optic/20 text-optic" : "bg-subtle text-ink2"
            }`}
          >
            {slotLabel}
          </span>
          <span className="truncate text-xs font-bold text-ink1">
            {kdata?.name || sym.split(".")[0]}
          </span>
          <span className="font-mono-num hidden text-[10px] text-ink2 sm:inline">
            {kdata?.code || sym.split(".")[0]}
          </span>
          {statusBadge && (
            <span
              className={`hidden rounded border px-1 py-0.5 text-[9px] font-medium xl:inline ${
                statusBadge.tone === "live"
                  ? "border-optic/40 bg-optic/10 text-optic"
                  : statusBadge.tone === "warn"
                    ? "border-gold/45 bg-gold/10 text-gold"
                    : statusBadge.tone === "closed"
                      ? "border-hairline bg-subtle text-ink1"
                      : "border-hairline bg-subtle text-ink2"
              }`}
            >
              {statusBadge.text}
            </span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <span
            key={flash ? `${sym}-${flash.seq}` : sym}
            className={`font-mono-num rounded px-1 py-0.5 text-xs font-bold ${
              livePct >= 0 ? "text-up" : "text-down"
            } ${flash ? (flash.dir === "up" ? "tick-flash-up" : "tick-flash-down") : ""}`}
          >
            {fmtPrice(livePrice)} {fmtPct(livePct)}
          </span>

          <InlineSymbolPicker onPick={(nextSym) => onReplace(nextSym)} />

          <button
            type="button"
            title="放大至单图精看"
            onClick={(e) => {
              e.stopPropagation();
              onExpandSingle();
            }}
            className="rounded p-1 text-ink2 hover:bg-subtle hover:text-optic"
          >
            <Maximize2 className="h-3 w-3" />
          </button>
        </div>
      </div>

      {/* Synchronized Chart Body */}
      <div className="relative min-h-[200px] flex-1">
        {loading && !kdata ? (
          <div className="flex h-full items-center justify-center text-[11px] text-ink2">
            加载 {sym}...
          </div>
        ) : !kdata && loadError ? (
          <div className="flex h-full items-center justify-center p-4 text-center text-[11px] text-up">
            {sym}：{loadError}
          </div>
        ) : kdata && kdata.bars.length === 0 ? (
          <div className="flex h-full items-center justify-center p-4 text-center text-[11px] text-ink2">
            暂无 {kdata.name || sym} K线数据
          </div>
        ) : kdata ? (
          <ProKlineChart
            symbol={kdata.symbol}
            period={effectivePeriod}
            bars={kdata.bars}
            intradayBars={kdata.intraday_bars}
            prevClose={kdata.quote.prevClose}
            chipBins={kdata.chip_bins}
            showMA={showMA}
            showBoll={false}
            showChip={false}
            subIndicator={subIndicator}
            trigPrice={0}
            stopPrice={0}
            pickMode={null}
            opticTheme={opticTheme}
            liveTick={tick}
            compact
            onPickPrice={() => {}}
          />
        ) : null}
      </div>
    </div>
  );
}

/**
 * Multi-Chart Dragon Monitor (双图强弱对比 / 四宫格盯龙台):
 * - Dual Mode: Stock A vs Stock B side-by-side + normalized intraday relative-strength spread curve
 * - Quad Mode: 2x2 synchronized dragon monitor with 1-click presets (主线前4龙 / 明日计划 / 自选前4)
 */
export function MultiChartMonitor() {
  const chartLayoutMode = useTerminalStore((s) => s.chartLayoutMode);
  const setChartLayoutMode = useTerminalStore((s) => s.setChartLayoutMode);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const compareSymbol = useTerminalStore((s) => s.compareSymbol);
  const setCompareSymbol = useTerminalStore((s) => s.setCompareSymbol);
  const quadSymbols = useTerminalStore((s) => s.quadSymbols);
  const setQuadSymbols = useTerminalStore((s) => s.setQuadSymbols);
  const setQuadSlot = useTerminalStore((s) => s.setQuadSlot);
  const klinePeriod = useTerminalStore((s) => s.klinePeriod);
  const klineRange = useTerminalStore((s) => s.klineRange);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const liveTicks = useRealtimeTickStore((s) => s.liveTicks);
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [dualPrimaryData, setDualPrimaryData] = useState<UniversalKlineResponse | null>(null);
  const [dualSecondaryData, setDualSecondaryData] = useState<UniversalKlineResponse | null>(null);
  const [loadingPreset, setLoadingPreset] = useState(false);

  const applyMainlinePreset = async () => {
    setLoadingPreset(true);
    try {
      const radar = await api.limitRadar();
      const picks = radar.slice(0, 4).map((x) => x.symbol);
      if (picks.length > 0) {
        setQuadSymbols(picks);
        pushToast({ title: "已一键装入：今日最强前 4 龙头", tone: "success" });
      } else {
        pushToast({ title: "暂无强势龙头榜单，保留当前格子", tone: "warn" });
      }
    } catch {
      pushToast({ title: "加载主线龙头失败", tone: "danger" });
    } finally {
      setLoadingPreset(false);
    }
  };

  const applyPlanPreset = () => {
    if (sopPicks.length === 0) {
      pushToast({ title: "明日计划池暂无股票，可先在复盘页添加", tone: "warn" });
      return;
    }
    const merged = [...sopPicks, ...watchlistItems.map((w) => w.symbol)];
    const dedup = Array.from(new Set(merged)).slice(0, 4);
    setQuadSymbols(dedup);
    pushToast({ title: "已一键装入：我的明日计划股", tone: "success" });
  };

  const applyWatchPreset = () => {
    if (watchlistItems.length === 0) {
      pushToast({ title: "自选列表为空，请先添加自选股", tone: "warn" });
      return;
    }
    setQuadSymbols(watchlistItems.slice(0, 4).map((w) => w.symbol));
    pushToast({ title: "已一键装入：自选前 4 股", tone: "success" });
  };

  if (chartLayoutMode === "dual") {
    const primarySym = activeSymbol.toUpperCase();
    const secondarySym = (compareSymbol || "300502.SZ").toUpperCase();

    return (
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-app">
        {/* Dual Mode Control Strip */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail/50 px-3 py-1.5 text-[11px]">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-up">主焦 A：{dualPrimaryData?.name || primarySym}</span>
            <button
              type="button"
              onClick={() => {
                setCompareSymbol(primarySym);
                selectStock(secondarySym, false);
              }}
              title="互换主焦与对比股"
              className="flex items-center gap-1 rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:border-optic/60 hover:text-ink1"
            >
              <ArrowLeftRight className="h-3 w-3 text-optic" />
              互换
            </button>
            <span className="font-semibold text-optic">
              对比 B：{dualSecondaryData?.name || secondarySym}
            </span>
          </div>
          <span className="text-[10.5px] text-ink2">
            提示：在左侧列表或任意页面右键股票可一键「设为双图强弱对比股」
          </span>
        </div>

        {/* Normalized Intraday Strength Overlay */}
        <DualCompareOverlay
          primary={dualPrimaryData}
          secondary={dualSecondaryData}
          primaryTick={liveTicks[primarySym]}
          secondaryTick={liveTicks[secondarySym]}
          opticTheme={opticTheme}
        />

        {/* Side-by-Side Synchronized Charts */}
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-2 p-2 md:grid-cols-2">
          <MultiChartTile
            symbol={primarySym}
            slotLabel="主焦 A"
            period={klinePeriod}
            range={klineRange}
            isActive
            onFocus={() => {}}
            onReplace={(sym) => selectStock(sym, false)}
            onExpandSingle={() => setChartLayoutMode("single")}
            onDataLoaded={setDualPrimaryData}
          />
          <MultiChartTile
            symbol={secondarySym}
            slotLabel="对比 B"
            period={klinePeriod}
            range={klineRange}
            isActive={false}
            onFocus={() => {}}
            onReplace={(sym) => setCompareSymbol(sym)}
            onExpandSingle={() => {
              selectStock(secondarySym, false);
              setChartLayoutMode("single");
            }}
            onDataLoaded={setDualSecondaryData}
          />
        </div>
      </div>
    );
  }

  // Quad Mode (四宫格盯龙台)
  const slots = [0, 1, 2, 3].map((i) => quadSymbols[i] || activeSymbol);
  const slotLabels = ["龙头 1", "中军 2", "助攻 3", "备选 4"];

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-app">
      {/* Smart 1-Click Dragon Presets Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail/60 px-3 py-1.5 text-[11px]">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-semibold text-ink1">一键装填盯龙格：</span>
          <button
            type="button"
            disabled={loadingPreset}
            onClick={applyMainlinePreset}
            className="flex items-center gap-1 rounded border border-up/45 bg-up/10 px-2 py-0.5 text-[10.5px] font-semibold text-up transition-colors hover:bg-up/20 disabled:opacity-50"
          >
            <Crown className="h-3 w-3" />
            {loadingPreset ? "装填中..." : "今日最强前4龙"}
          </button>
          <button
            type="button"
            onClick={applyPlanPreset}
            className="flex items-center gap-1 rounded border border-gold/45 bg-gold/10 px-2 py-0.5 text-[10.5px] font-semibold text-gold transition-colors hover:bg-gold/20"
          >
            <Compass className="h-3 w-3" />
            我的明日计划
          </button>
          <button
            type="button"
            onClick={applyWatchPreset}
            className="flex items-center gap-1 rounded border border-optic/45 bg-optic/10 px-2 py-0.5 text-[10.5px] font-semibold text-optic transition-colors hover:bg-optic/20"
          >
            <Star className="h-3 w-3" />
            自选前4股
          </button>
        </div>
        <span className="hidden text-[10.5px] text-ink2 xl:inline">
          点击任意格联动右侧 AI 副驾驶与龙虎情报 · 右键任意股可随时装入格子
        </span>
      </div>

      {/* 2x2 Synchronized Grid */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-2 p-2 md:grid-cols-2 md:grid-rows-2">
        {slots.map((sym, idx) => (
          <MultiChartTile
            key={`quad-${idx}`}
            symbol={sym}
            slotLabel={slotLabels[idx]}
            period={klinePeriod}
            range={klineRange}
            isActive={sym.toUpperCase() === activeSymbol.toUpperCase()}
            onFocus={() => selectStock(sym, false)}
            onReplace={(nextSym) => setQuadSlot(idx, nextSym)}
            onExpandSingle={() => {
              selectStock(sym, false);
              setChartLayoutMode("single");
            }}
          />
        ))}
      </div>
    </div>
  );
}
