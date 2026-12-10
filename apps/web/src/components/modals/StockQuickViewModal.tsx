"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  ArrowLeft,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  Dna,
  FolderPlus,
  Grid2x2,
  Plus,
  RefreshCw,
  Sparkles,
  Star,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice, fmtRatio } from "@/lib/formatters";
import { formatKlineStatusBadge, isAshareIntradayWindow } from "@/lib/klineHelpers";
import { VIEW_LABELS } from "@/lib/routes";
import { persistSopPicks } from "@/lib/sopSync";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type {
  KlineMarkerItem,
  KlineMarkersPayload,
  KlinePeriod,
  KlineRange,
  UniversalKlineResponse,
} from "@/types/terminal";
import { KlineMarkerCard } from "@/components/workstation/KlineMarkerCard";
import { ProKlineChart } from "@/components/workstation/ProKlineChart";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { ChartSkeleton } from "@/components/shared/SkeletonLoader";
import { StockIntelTab } from "@/components/workstation/StockIntelTab";

const PERIODS: Array<{ id: KlinePeriod; label: string }> = [
  { id: "day", label: "日K" },
  { id: "week", label: "周K" },
  { id: "month", label: "月K" },
];

const RANGES: Array<{ id: KlineRange; label: string }> = [
  { id: "6m", label: "近半年" },
  { id: "1y", label: "近1年" },
  { id: "3y", label: "近3年" },
  { id: "all", label: "全部" },
];

/**
 * In-Place Stock Detail Quick-View Overlay with Rapid Queue Scanner:
 * - Preserves the underlying page (盘后复盘 / 选股入池 / 题材异动 / 连板梯队) 100% mounted behind
 * - Supports ← / → (or J / K) rapid flipping across the active stock list without closing
 * - Single-key tagging: W (自选), P (明日计划), R (入研究池), Q (装四宫格), Enter (全屏盯盘), Esc (返回)
 */
export function StockQuickViewModal() {
  const quickViewSymbol = useTerminalStore((s) => s.quickViewSymbol);
  const quickViewQueue = useTerminalStore((s) => s.quickViewQueue);
  const quickViewQueueTitle = useTerminalStore((s) => s.quickViewQueueTitle);
  const quickViewIndex = useTerminalStore((s) => s.quickViewIndex);
  const stepQuickView = useTerminalStore((s) => s.stepQuickView);
  const closeQuickView = useTerminalStore((s) => s.closeQuickView);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const loadIntoQuad = useTerminalStore((s) => s.loadIntoQuad);
  const activeView = useTerminalStore((s) => s.activeView);
  const klinePeriod = useTerminalStore((s) => s.klinePeriod);
  const setKlinePeriod = useTerminalStore((s) => s.setKlinePeriod);
  const klineRange = useTerminalStore((s) => s.klineRange);
  const setKlineRange = useTerminalStore((s) => s.setKlineRange);
  const subIndicator = useTerminalStore((s) => s.subIndicator);
  const setSubIndicator = useTerminalStore((s) => s.setSubIndicator);
  const showMA = useTerminalStore((s) => s.showMA);
  const toggleMA = useTerminalStore((s) => s.toggleMA);
  const showChip = useTerminalStore((s) => s.showChip);
  const toggleChip = useTerminalStore((s) => s.toggleChip);
  const showBoll = useTerminalStore((s) => s.showBoll);
  const toggleBoll = useTerminalStore((s) => s.toggleBoll);
  const showKlineMarkers = useTerminalStore((s) => s.showKlineMarkers);
  const toggleKlineMarkers = useTerminalStore((s) => s.toggleKlineMarkers);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const liveTicks = useRealtimeTickStore((s) => s.liveTicks);
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const researchPool = useTerminalStore((s) => s.researchPool);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const customTrigPrice = useTerminalStore((s) => s.customTrigPrice);
  const customStopPrice = useTerminalStore((s) => s.customStopPrice);
  const customPricesSymbol = useTerminalStore((s) => s.customPricesSymbol);
  const customPricesPinned = useTerminalStore((s) => s.customPricesPinned);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const effectivePeriod: KlinePeriod = klinePeriod === "intraday" ? "day" : klinePeriod;

  const [kdata, setKdata] = useState<UniversalKlineResponse | null>(null);
  const [markerData, setMarkerData] = useState<KlineMarkersPayload | null>(null);
  const [selectedMarker, setSelectedMarker] = useState<KlineMarkerItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [bgRefreshFailed, setBgRefreshFailed] = useState(false);
  const [pooling, setPooling] = useState(false);
  const fetchSeqRef = useRef(0);

  const sym = (kdata?.symbol || quickViewSymbol || "").toUpperCase();
  const inWatch = watchlistItems.some((w) => w.symbol === sym);
  const inPlan = sopPicks.includes(sym);
  const backLabel = VIEW_LABELS[activeView] || "上一页";
  const hasQueue = quickViewQueue.length > 1 && quickViewIndex >= 0;
  const currentQueueItem = hasQueue ? quickViewQueue[quickViewIndex] : null;

  const loadQuickKline = useCallback(
    async (opts?: { refresh?: boolean; background?: boolean }) => {
      if (!quickViewSymbol) return;
      const seq = ++fetchSeqRef.current;
      const isBg = Boolean(opts?.background);
      if (isBg) {
        setRefreshing(true);
      } else {
        setLoading(true);
        setFetchError(null);
        setBgRefreshFailed(false);
        setSelectedMarker(null);
      }
      try {
        const res = await api.kline(quickViewSymbol, effectivePeriod, klineRange, {
          refresh: Boolean(opts?.refresh),
        });
        if (seq !== fetchSeqRef.current) return;
        setKdata(res);
        setFetchError(null);
        setBgRefreshFailed(false);
      } catch (err) {
        if (seq !== fetchSeqRef.current) return;
        if (isBg) {
          setBgRefreshFailed(true);
        } else {
          setKdata(null);
          setFetchError(err instanceof Error && err.message ? err.message : "行情拉取失败，请重试");
        }
      } finally {
        if (seq === fetchSeqRef.current) {
          if (isBg) setRefreshing(false);
          else setLoading(false);
        }
      }
    },
    [quickViewSymbol, effectivePeriod, klineRange]
  );

  useEffect(() => {
    void loadQuickKline();
  }, [loadQuickKline]);

  useEffect(() => {
    if (!quickViewSymbol) return;
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      if (!isAshareIntradayWindow()) return;
      void loadQuickKline({ background: true });
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [quickViewSymbol, loadQuickKline]);

  useEffect(() => {
    if (!quickViewSymbol || effectivePeriod !== "day") {
      setMarkerData(null);
      return;
    }
    let alive = true;
    api
      .stockKlineMarkers(quickViewSymbol, klineRange)
      .then((res) => alive && setMarkerData(res))
      .catch(() => alive && setMarkerData(null));
    return () => {
      alive = false;
    };
  }, [quickViewSymbol, effectivePeriod, klineRange]);

  const handleToggleWatch = useCallback(async () => {
    if (!sym) return;
    if (!accessToken) {
      openGuestAuthGate("登录后可同步和管理你的专属自选股");
      return;
    }
    try {
      const res = inWatch
        ? await api.removeWatchlist(accessToken, sym)
        : await api.addWatchlist(accessToken, sym, "主线核心");
      setWatchlist(res.groups, res.items);
      pushToast({
        title: inWatch ? `已移出自选：${kdata?.name || sym}` : `已加入自选：${kdata?.name || sym}`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "自选操作失败", description: String(err), tone: "danger" });
    }
  }, [accessToken, inWatch, kdata?.name, openGuestAuthGate, pushToast, setWatchlist, sym]);

  const handleQuickPool = useCallback(async () => {
    if (!sym || pooling) return;
    if (!accessToken) {
      openGuestAuthGate("登录后可将标的加入研选作战池并自动测算低吸与结构止损");
      return;
    }
    setPooling(true);
    try {
      const pool = await api.addResearchPool(accessToken, [sym], `${backLabel}快览加入`);
      setResearchPool(pool);
      pushToast({ title: `已加入研究池并完成量化风控评级：${kdata?.name || sym}`, tone: "success" });
    } catch (err) {
      pushToast({ title: "入池失败", description: String(err), tone: "danger" });
    } finally {
      setPooling(false);
    }
  }, [accessToken, backLabel, kdata?.name, openGuestAuthGate, pooling, pushToast, setResearchPool, sym]);

  const handleTogglePlan = useCallback(async () => {
    if (!sym) return;
    if (!accessToken) {
      openGuestAuthGate("登录后可保存并同步《明日博弈计划》观察标的");
      return;
    }
    const nm = kdata?.name || sym;
    if (inPlan) {
      await persistSopPicks(
        accessToken,
        sopPicks.filter((x) => x !== sym)
      );
      pushToast({ title: `已移出明日计划：${nm}`, tone: "info" });
      return;
    }
    await persistSopPicks(accessToken, [...sopPicks, sym]);
    pushToast({ title: `已加入并保存明日计划：${nm}`, tone: "success" });
  }, [accessToken, inPlan, kdata?.name, openGuestAuthGate, pushToast, sopPicks, sym]);

  // Rapid Scanner Hotkeys inside Quick-View Modal
  useEffect(() => {
    if (!quickViewSymbol) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toUpperCase() || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target?.isContentEditable) {
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return;

      const key = e.key.toLowerCase();
      if (e.key === "ArrowLeft" || key === "k") {
        if (hasQueue) {
          e.preventDefault();
          stepQuickView(-1);
        }
        return;
      }
      if (e.key === "ArrowRight" || key === "j") {
        if (hasQueue) {
          e.preventDefault();
          stepQuickView(1);
        }
        return;
      }
      if (key === "w") {
        e.preventDefault();
        void handleToggleWatch();
        return;
      }
      if (key === "p") {
        e.preventDefault();
        handleTogglePlan();
        return;
      }
      if (key === "r") {
        e.preventDefault();
        void handleQuickPool();
        return;
      }
      if (key === "q") {
        e.preventDefault();
        loadIntoQuad(sym, undefined, true);
        pushToast({ title: `已装入四宫格盯龙：${kdata?.name || sym}`, tone: "success" });
        return;
      }
      if (e.key === "Enter") {
        e.preventDefault();
        openFullWatch(sym);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    quickViewSymbol,
    hasQueue,
    stepQuickView,
    handleToggleWatch,
    handleTogglePlan,
    handleQuickPool,
    loadIntoQuad,
    openFullWatch,
    pushToast,
    kdata?.name,
    sym,
  ]);

  if (!quickViewSymbol) return null;

  const tick = liveTicks[sym];
  const statusBadge = formatKlineStatusBadge(kdata, bgRefreshFailed);
  const livePrice = tick?.price ?? kdata?.quote.price ?? 0;
  const livePct = tick?.pct_chg ?? kdata?.quote.pctChg ?? 0;
  const matchedPool = researchPool.find((p) => p.symbol.toUpperCase() === sym);
  const usePinned = customPricesPinned && customPricesSymbol === sym;
  const trigPx =
    matchedPool && matchedPool.strike_low > 0
      ? Number(((matchedPool.strike_low + matchedPool.strike_high) / 2).toFixed(2))
      : usePinned && customTrigPrice > 0
      ? customTrigPrice
      : kdata
      ? Number((kdata.quote.ma5 * 0.99).toFixed(2))
      : 0;
  const stopPx =
    matchedPool && matchedPool.stop_price > 0
      ? matchedPool.stop_price
      : usePinned && customStopPrice > 0
      ? customStopPrice
      : kdata
      ? Number((kdata.quote.ma10 * 0.96).toFixed(2))
      : 0;

  return (
    <Dialog.Root
      open={Boolean(quickViewSymbol)}
      onOpenChange={(open) => {
        if (!open) closeQuickView();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/70 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-pop-in fixed inset-2.5 z-50 mx-auto flex max-w-[1460px] flex-col overflow-hidden rounded-2xl border border-line-strong shadow-2xl outline-none md:inset-5"
        >
          {/* Top Bar: Prominent Back Button + Rapid Queue Flipper + Live Quote Strip + Actions */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-3.5 py-2">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={closeQuickView}
                className="flex items-center gap-1 rounded-md border border-optic/50 bg-optic/15 px-2.5 py-1 text-xs font-bold text-optic transition-colors hover:bg-optic hover:text-slate-950"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                返回{backLabel}
                <span className="font-mono-num hidden text-[10px] opacity-75 sm:inline">(Esc)</span>
              </button>

              {/* Rapid Queue Flip Controls (← / →) */}
              {hasQueue && (
                <div className="flex items-center gap-1 rounded-md border border-hairline bg-subtle/90 px-1.5 py-0.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() => stepQuickView(-1)}
                    title="上一只股票 (← 或 K)"
                    className="rounded p-0.5 text-ink2 transition-colors hover:bg-panel hover:text-ink1"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                  </button>
                  <span className="font-mono-num px-1 text-[10.5px] font-semibold text-ink1">
                    {quickViewIndex + 1}/{quickViewQueue.length}
                  </span>
                  {quickViewQueueTitle && (
                    <span className="hidden max-w-[110px] truncate text-[10px] text-ink2 xl:inline">
                      · {quickViewQueueTitle}
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => stepQuickView(1)}
                    title="下一只股票 (→ 或 J)"
                    className="rounded p-0.5 text-ink2 transition-colors hover:bg-panel hover:text-ink1"
                  >
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}

              <div className="flex flex-wrap items-baseline gap-2 border-l border-hairline pl-2.5">
                <Dialog.Title className="text-sm font-bold text-ink1">
                  {kdata?.name || currentQueueItem?.name || sym}
                </Dialog.Title>
                <span className="font-mono-num text-xs text-ink2">{sym.split(".")[0]}</span>
                {currentQueueItem?.tag && (
                  <span className="rounded border border-up/40 bg-up/10 px-1.5 py-0.5 text-[10px] font-semibold text-up">
                    {currentQueueItem.tag}
                  </span>
                )}
                {kdata?.industry && (
                  <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                    {kdata.industry}
                  </span>
                )}
                {livePrice > 0 && (
                  <>
                    <span
                      className={`font-mono-num text-base font-extrabold ${
                        livePct >= 0 ? "text-up" : "text-down"
                      }`}
                    >
                      {fmtPrice(livePrice)}
                    </span>
                    <span
                      className={`font-mono-num text-xs font-bold ${
                        livePct >= 0 ? "text-up" : "text-down"
                      }`}
                    >
                      {fmtPct(livePct)}
                    </span>
                  </>
                )}
                {kdata && (
                  <span className="font-mono-num hidden text-[11px] text-ink2 xl:inline">
                    额 {kdata.quote.turnoverYi.toFixed(1)}亿 · 量比 {fmtRatio(kdata.quote.volMult)}
                  </span>
                )}
              </div>
            </div>

            {/* Single-Key Rapid Tagging Toolbar */}
            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
              <button
                type="button"
                onClick={handleToggleWatch}
                title="快捷键 W"
                className={`flex items-center gap-1 rounded-md border px-2 py-1 font-medium transition-colors ${
                  inWatch
                    ? "border-gold/50 bg-gold/15 text-gold"
                    : "border-hairline bg-subtle text-ink1 hover:border-gold/50"
                }`}
              >
                <Star className={`h-3 w-3 ${inWatch ? "fill-gold" : ""}`} />
                {inWatch ? "已自选" : "自选"}
                <span className="pgc-kbd ml-0.5 hidden sm:inline-flex">W</span>
              </button>

              <FollowToggleButton
                targetType="STOCK"
                targetKey={sym}
                targetName={kdata?.name || currentQueueItem?.name || sym}
                size="xs"
                followedLabel="已提醒"
                unfollowedLabel="关注提醒"
              />

              <button
                type="button"
                disabled={pooling}
                onClick={handleQuickPool}
                title="快捷键 R"
                className="flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2 py-1 font-medium text-ink1 hover:border-optic/50 hover:text-optic disabled:opacity-50"
              >
                <FolderPlus className="h-3 w-3 text-optic" />
                {pooling ? "评级中..." : "入池"}
                <span className="pgc-kbd ml-0.5 hidden sm:inline-flex">R</span>
              </button>

              <button
                type="button"
                onClick={handleTogglePlan}
                title="快捷键 P"
                className={`flex items-center gap-1 rounded-md border px-2 py-1 font-semibold transition-colors ${
                  inPlan
                    ? "border-gold/45 bg-gold/15 text-gold"
                    : "border-optic/45 bg-optic/15 text-optic hover:bg-optic hover:text-slate-950"
                }`}
              >
                <Plus className="h-3 w-3" />
                {inPlan ? "已在计划" : "明日计划"}
                <span className="pgc-kbd ml-0.5 hidden sm:inline-flex">P</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  loadIntoQuad(sym, undefined, true);
                  pushToast({ title: `已装入四宫格盯龙：${kdata?.name || sym}`, tone: "success" });
                }}
                title="装入四宫格盯龙台 (快捷键 Q)"
                className="hidden items-center gap-1 rounded-md border border-hairline bg-subtle px-2 py-1 font-medium text-ink1 hover:border-gold/50 hover:text-gold md:flex"
              >
                <Grid2x2 className="h-3 w-3 text-gold" />
                装四宫格
                <span className="pgc-kbd ml-0.5">Q</span>
              </button>

              <button
                type="button"
                onClick={() => openFullWatch(sym)}
                title="进入全屏实盘看盘 (快捷键 Enter)"
                className="flex items-center gap-1 rounded-md bg-gold px-2.5 py-1 font-bold text-slate-950 hover:opacity-90"
              >
                实盘全屏
                <ArrowUpRight className="h-3.5 w-3.5" />
              </button>

              <Dialog.Close
                title="关闭快览返回原页 (Esc)"
                className="rounded-md border border-hairline p-1 text-ink2 hover:bg-subtle hover:text-ink1"
              >
                <X className="h-4 w-4" />
              </Dialog.Close>
            </div>
          </div>

          {/* Main Split: Left 8 cols = Full Interactive K-Line | Right 4 cols = Dragon-Tiger & Popularity Intel */}
          <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-hairline overflow-hidden lg:grid-cols-12 lg:divide-x lg:divide-y-0">
            {/* Left: Interactive ProKlineChart */}
            <div className="flex min-h-[360px] flex-col overflow-hidden bg-app lg:col-span-8">
              {/* Period / Range / Indicator Toolbar */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail px-3 py-1.5 text-[11px]">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="flex items-center gap-0.5 rounded bg-subtle p-0.5">
                    {PERIODS.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => setKlinePeriod(p.id)}
                        className={`rounded px-2 py-0.5 font-medium transition-colors ${
                          effectivePeriod === p.id
                            ? "bg-panel font-semibold text-ink1"
                            : "text-ink2 hover:text-ink1"
                        }`}
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>

                  <div className="flex items-center gap-0.5 rounded bg-subtle p-0.5">
                    {RANGES.map((r) => (
                      <button
                        key={r.id}
                        type="button"
                        onClick={() => setKlineRange(r.id)}
                        className={`rounded px-1.5 py-0.5 text-[10.5px] transition-colors ${
                          klineRange === r.id
                            ? "bg-panel font-semibold text-optic"
                            : "text-ink2 hover:text-ink1"
                        }`}
                      >
                        {r.label}
                      </button>
                    ))}
                  </div>

                  <span
                    className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${
                      statusBadge.tone === "live"
                        ? "border-optic/45 bg-optic/10 text-optic"
                        : statusBadge.tone === "closed"
                        ? "border-hairline bg-subtle text-ink2"
                        : statusBadge.tone === "warn"
                        ? "border-gold/45 bg-gold/10 text-gold"
                        : "border-hairline bg-subtle text-ink2/80"
                    }`}
                  >
                    {statusBadge.text}
                  </span>
                  <button
                    type="button"
                    disabled={loading || refreshing}
                    onClick={() => void loadQuickKline({ refresh: true, background: Boolean(kdata) })}
                    className="flex items-center gap-0.5 rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:border-optic/60 hover:text-ink1 disabled:opacity-50"
                  >
                    <RefreshCw className={`h-2.5 w-2.5 ${refreshing ? "animate-spin" : ""}`} />
                    刷新
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-1">
                  <button
                    type="button"
                    onClick={toggleMA}
                    className={`rounded border px-1.5 py-0.5 text-[10px] ${
                      showMA
                        ? "border-gold/50 bg-gold/15 text-gold"
                        : "border-hairline bg-subtle text-ink2"
                    }`}
                  >
                    均线
                  </button>
                  <button
                    type="button"
                    onClick={toggleChip}
                    className={`rounded border px-1.5 py-0.5 text-[10px] ${
                      showChip
                        ? "border-optic/50 bg-optic/15 text-optic"
                        : "border-hairline bg-subtle text-ink2"
                    }`}
                  >
                    筹码
                  </button>
                  <button
                    type="button"
                    onClick={toggleBoll}
                    className={`rounded border px-1.5 py-0.5 text-[10px] ${
                      showBoll
                        ? "border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn"
                        : "border-hairline bg-subtle text-ink2"
                    }`}
                  >
                    布林
                  </button>
                  {effectivePeriod === "day" && (
                    <button
                      type="button"
                      onClick={toggleKlineMarkers}
                      className={`flex items-center gap-0.5 rounded border px-1.5 py-0.5 text-[10px] ${
                        showKlineMarkers
                          ? "border-gold/50 bg-gold/15 font-semibold text-gold"
                          : "border-hairline bg-subtle text-ink2"
                      }`}
                    >
                      <Dna className="h-2.5 w-2.5" />
                      基因
                    </button>
                  )}
                  <div className="ml-1 flex items-center gap-0.5 rounded bg-subtle p-0.5">
                    <button
                      type="button"
                      onClick={() => setSubIndicator("vol")}
                      className={`rounded px-1.5 py-0.5 text-[10px] ${
                        subIndicator === "vol" ? "bg-panel text-ink1" : "text-ink2"
                      }`}
                    >
                      量能
                    </button>
                    <button
                      type="button"
                      onClick={() => setSubIndicator("macd")}
                      className={`rounded px-1.5 py-0.5 text-[10px] ${
                        subIndicator === "macd" ? "bg-panel text-ink1" : "text-ink2"
                      }`}
                    >
                      MACD
                    </button>
                  </div>
                </div>
              </div>

              {/* Chart Body */}
              <div className="relative min-h-0 flex-1">
                {loading && !kdata ? (
                  <div className="h-full p-3">
                    <ChartSkeleton
                      heightClass="h-full min-h-[340px]"
                      label={`正在加载 ${sym} 多周期 K 线与筹码分布`}
                    />
                  </div>
                ) : fetchError && !kdata ? (
                  <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center text-xs text-ink2">
                    <span className="font-semibold text-ink1">暂未获取到 {sym} K 线行情</span>
                    <span className="text-[11px]">{fetchError}</span>
                    <button
                      type="button"
                      onClick={() => void loadQuickKline({ refresh: true })}
                      className="inline-flex items-center gap-1 rounded border border-optic/50 bg-optic/15 px-3 py-1 font-semibold text-optic hover:bg-optic hover:text-slate-950"
                    >
                      <RefreshCw className="h-3 w-3" />
                      重新加载
                    </button>
                  </div>
                ) : kdata && kdata.bars.length > 0 ? (
                  <>
                    <ProKlineChart
                      symbol={kdata.symbol}
                      period={effectivePeriod}
                      bars={kdata.bars}
                      intradayBars={kdata.intraday_bars}
                      prevClose={kdata.quote.prevClose}
                      chipBins={kdata.chip_bins}
                      showMA={showMA}
                      showBoll={showBoll}
                      showChip={showChip}
                      subIndicator={subIndicator}
                      trigPrice={trigPx}
                      stopPrice={stopPx}
                      markers={markerData?.markers ?? []}
                      showMarkers={showKlineMarkers}
                      onSelectMarker={(m) => setSelectedMarker(m)}
                      pickMode={null}
                      opticTheme={opticTheme}
                      liveTick={tick}
                      onPickPrice={() => {}}
                    />
                    {effectivePeriod === "day" && showKlineMarkers && (
                      <KlineMarkerCard
                        payload={markerData}
                        selectedMarker={selectedMarker}
                        onSelectMarker={setSelectedMarker}
                      />
                    )}
                  </>
                ) : (
                  <div className="flex h-full flex-col items-center justify-center gap-2 text-xs text-ink2">
                    <span>暂无该标的真实 K 线行情数据</span>
                    <button
                      type="button"
                      onClick={() => void loadQuickKline({ refresh: true })}
                      className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle px-2.5 py-1 text-[11px] text-ink1 hover:border-optic/60"
                    >
                      <RefreshCw className="h-3 w-3" />
                      刷新
                    </button>
                  </div>
                )}
              </div>

              {/* Footer Quick Reference & Rapid Scan Hints */}
              <div className="font-mono-num flex flex-wrap items-center justify-between gap-2 border-t border-hairline bg-panel px-3 py-1.5 text-[10.5px] text-ink2">
                {kdata ? (
                  <div className="flex flex-wrap items-center gap-3">
                    <span>
                      MA5 <b className="text-gold">{fmtPrice(kdata.quote.ma5)}</b>
                    </span>
                    <span>
                      MA10 <b className="text-optic">{fmtPrice(kdata.quote.ma10)}</b>
                    </span>
                    <span>
                      MA20 <b className="text-purpleWarn">{fmtPrice(kdata.quote.ma20)}</b>
                    </span>
                    <span>
                      参考低吸 <b className="text-gold">{fmtPrice(trigPx)}</b>
                    </span>
                    <span>
                      参考止损 <b className="text-down">{fmtPrice(stopPx)}</b>
                    </span>
                  </div>
                ) : (
                  <span className="font-sans">
                    {hasQueue ? "按 ← / → 极速连翻当前列表下一只" : "按 W 自选 · P 明日计划 · R 入研究池"}
                  </span>
                )}

                <div className="flex items-center gap-3">
                  {hasQueue && (
                    <span className="hidden items-center gap-1 font-sans text-[10px] text-ink2 xl:flex">
                      <span className="pgc-kbd">←</span>
                      <span className="pgc-kbd">→</span> 连翻扫票
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() =>
                      openFullWatch(sym, {
                        rightTab: "copilot",
                        question: `请结合今日量价、均线、筹码和龙虎榜诊断 ${kdata?.name || sym} 的买卖点与风险`,
                      })
                    }
                    className="flex items-center gap-1 font-sans text-[11px] font-semibold text-optic hover:underline"
                  >
                    <Sparkles className="h-3 w-3" />
                    去 AI 副驾驶深度诊股 ➔
                  </button>
                </div>
              </div>
            </div>

            {/* Right: Stock Dragon-Tiger, Popularity Crowding, Anomaly Watch & Catalysts */}
            <div className="flex min-h-0 flex-col overflow-hidden bg-rail lg:col-span-4">
              <div className="flex items-center justify-between border-b border-hairline bg-panel px-3 py-1.5 text-[11px] font-bold text-ink1">
                <span>龙虎榜 · 人气拥挤度 · 异动红线</span>
                <span className="font-mono-num text-[10px] font-normal text-ink2">{sym}</span>
              </div>
              <StockIntelTab
                onAskIntelDiagnose={(question) =>
                  openFullWatch(sym, { rightTab: "copilot", question })
                }
              />
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
