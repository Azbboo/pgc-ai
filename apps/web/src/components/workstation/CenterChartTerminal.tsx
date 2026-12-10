"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  BellPlus,
  Calculator,
  Columns2,
  Crosshair,
  Dna,
  FolderPlus,
  Grid2x2,
  History,
  Maximize2,
  Minimize2,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  RefreshCw,
  Sparkles,
  Square,
  Star,
} from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice, fmtRatio } from "@/lib/formatters";
import { formatKlineStatusBadge, isAshareIntradayWindow } from "@/lib/klineHelpers";
import { VIEW_LABELS } from "@/lib/routes";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type {
  ChartLayoutMode,
  KlineMarkerItem,
  KlineMarkersPayload,
  KlinePeriod,
  KlineRange,
  UniversalKlineResponse,
} from "@/types/terminal";
import { PriceRulerBar } from "@/components/shared/PriceRulerBar";
import { ChartSkeleton } from "@/components/shared/SkeletonLoader";
import { KlineMarkerCard } from "./KlineMarkerCard";
import { ProKlineChart } from "./ProKlineChart";

const MultiChartMonitor = dynamic(
  () => import("./MultiChartMonitor").then((m) => m.MultiChartMonitor),
  { ssr: false }
);
const RiskSandboxCard = dynamic(
  () => import("./RiskSandboxCard").then((m) => m.RiskSandboxCard),
  { ssr: false }
);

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

const LAYOUT_MODES: Array<{ id: ChartLayoutMode; label: string; title: string }> = [
  { id: "single", label: "单图", title: "单图精看模式" },
  { id: "dual", label: "双图对比", title: "双图强弱对比 + 区间收益同轴叠加" },
  { id: "quad", label: "四宫格", title: "2×2 四宫格同屏盯龙台" },
];

/** Center chart terminal supporting Single Pro Chart, Dual Strength Compare, Quad Dragon Monitor, and Collapsible Focus Mode. */
export function CenterChartTerminal({ onAskAgent }: { onAskAgent: (question: string) => void }) {
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const previousView = useTerminalStore((s) => s.previousView);
  const returnToPreviousView = useTerminalStore((s) => s.returnToPreviousView);
  const chartLayoutMode = useTerminalStore((s) => s.chartLayoutMode);
  const setChartLayoutMode = useTerminalStore((s) => s.setChartLayoutMode);
  const leftPaneCollapsed = useTerminalStore((s) => s.leftPaneCollapsed);
  const rightPaneCollapsed = useTerminalStore((s) => s.rightPaneCollapsed);
  const focusMode = useTerminalStore((s) => s.focusMode);
  const toggleLeftPane = useTerminalStore((s) => s.toggleLeftPane);
  const toggleRightPane = useTerminalStore((s) => s.toggleRightPane);
  const toggleFocusMode = useTerminalStore((s) => s.toggleFocusMode);
  const klinePeriod = useTerminalStore((s) => s.klinePeriod);
  const setKlinePeriod = useTerminalStore((s) => s.setKlinePeriod);
  const klineRange = useTerminalStore((s) => s.klineRange);
  const setKlineRange = useTerminalStore((s) => s.setKlineRange);
  const klineAdjustMode = useTerminalStore((s) => s.klineAdjustMode);
  const setKlineAdjustMode = useTerminalStore((s) => s.setKlineAdjustMode);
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
  const showRiskSandbox = useTerminalStore((s) => s.showRiskSandbox);
  const toggleRiskSandbox = useTerminalStore((s) => s.toggleRiskSandbox);
  const setShowRiskSandbox = useTerminalStore((s) => s.setShowRiskSandbox);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const pickMode = useTerminalStore((s) => s.pickMode);
  const setPickMode = useTerminalStore((s) => s.setPickMode);
  const customTrigPrice = useTerminalStore((s) => s.customTrigPrice);
  const customStopPrice = useTerminalStore((s) => s.customStopPrice);
  const customTargetPrice = useTerminalStore((s) => s.customTargetPrice);
  const setCustomPrices = useTerminalStore((s) => s.setCustomPrices);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const liveTicks = useRealtimeTickStore((s) => s.liveTicks);
  const tickFlash = useRealtimeTickStore((s) => s.tickFlash);
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const researchPool = useTerminalStore((s) => s.researchPool);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const setRightTab = useTerminalStore((s) => s.setRightTab);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const [kdata, setKdata] = useState<UniversalKlineResponse | null>(null);
  const [markerData, setMarkerData] = useState<KlineMarkersPayload | null>(null);
  const [selectedMarker, setSelectedMarker] = useState<KlineMarkerItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [pooling, setPooling] = useState(false);
  const reqSeqRef = useRef(0);

  const effectivePeriod: KlinePeriod = klinePeriod === "intraday" ? "day" : klinePeriod;

  useEffect(() => {
    const seq = ++reqSeqRef.current;
    let alive = true;
    setLoading(true);
    setLoadError(null);
    setKdata(null);
    setSelectedMarker(null);
    api
      .kline(activeSymbol, effectivePeriod, klineRange, { adjust: klineAdjustMode })
      .then((res) => {
        if (!alive || seq !== reqSeqRef.current) return;
        setKdata(res);
        setLoadError(null);
        const st = useTerminalStore.getState();
        const keepPinned =
          st.customPricesPinned && st.customPricesSymbol === activeSymbol.toUpperCase();
        if (!keepPinned) {
          setCustomPrices({
            trig: Number((res.quote.ma5 * 0.99).toFixed(2)),
            stop: Number((res.quote.ma10 * 0.96).toFixed(2)),
            target: Number((res.quote.price * 1.15).toFixed(2)),
            symbol: activeSymbol,
            pinned: false,
          });
        }
      })
      .catch((err) => {
        if (!alive || seq !== reqSeqRef.current) return;
        setKdata(null);
        setLoadError(err instanceof Error && err.message ? err.message : "K线数据暂时不可用，请点击刷新重试");
      })
      .finally(() => {
        if (alive && seq === reqSeqRef.current) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [activeSymbol, effectivePeriod, klineRange, klineAdjustMode, setCustomPrices]);

  // Silent 30s refresh during CST trading hours (09:15~15:05) to update the last K-line candle
  useEffect(() => {
    let alive = true;
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      if (!isAshareIntradayWindow()) return;
      const seq = reqSeqRef.current;
      api
        .kline(activeSymbol, effectivePeriod, klineRange, { adjust: klineAdjustMode })
        .then((res) => {
          if (!alive || seq !== reqSeqRef.current) return;
          setKdata(res);
          setLoadError(null);
        })
        .catch(() => {});
    }, 30_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [activeSymbol, effectivePeriod, klineRange, klineAdjustMode]);

  const handleManualRefresh = useCallback(async () => {
    const seq = ++reqSeqRef.current;
    setRefreshing(true);
    setLoadError(null);
    try {
      const res = await api.kline(activeSymbol, effectivePeriod, klineRange, {
        refresh: true,
        adjust: klineAdjustMode,
      });
      if (seq !== reqSeqRef.current) return;
      setKdata(res);
      const st = useTerminalStore.getState();
      const keepPinned =
        st.customPricesPinned && st.customPricesSymbol === activeSymbol.toUpperCase();
      if (!keepPinned) {
        setCustomPrices({
          trig: Number((res.quote.ma5 * 0.99).toFixed(2)),
          stop: Number((res.quote.ma10 * 0.96).toFixed(2)),
          target: Number((res.quote.price * 1.15).toFixed(2)),
          symbol: activeSymbol,
          pinned: false,
        });
      }
    } catch (err) {
      if (seq !== reqSeqRef.current) return;
      setLoadError(err instanceof Error && err.message ? err.message : "刷新失败，请稍后重试");
    } finally {
      if (seq === reqSeqRef.current) setRefreshing(false);
    }
  }, [activeSymbol, effectivePeriod, klineRange, klineAdjustMode, setCustomPrices]);

  // Fetch K-Line DNA & Hot-Money Footprint Markers on daily K-line
  useEffect(() => {
    if (effectivePeriod !== "day" || chartLayoutMode !== "single") {
      setMarkerData(null);
      return;
    }
    let alive = true;
    api
      .stockKlineMarkers(activeSymbol, klineRange)
      .then((res) => alive && setMarkerData(res))
      .catch(() => alive && setMarkerData(null));
    return () => {
      alive = false;
    };
  }, [activeSymbol, effectivePeriod, klineRange, chartLayoutMode]);

  const symKey = (kdata?.symbol || activeSymbol).toUpperCase();
  const statusBadge = kdata ? formatKlineStatusBadge(kdata) : null;
  const tick = liveTicks[symKey];
  const flash = tickFlash[symKey];
  const livePrice = tick?.price ?? kdata?.quote.price ?? 0;
  const livePct = tick?.pct_chg ?? kdata?.quote.pctChg ?? 0;
  const inWatchlist = watchlistItems.some((w) => w.symbol === symKey);

  const toggleWatchlist = async () => {
    if (!accessToken) {
      openGuestAuthGate("登录后可同步和管理你的专属自选股");
      return;
    }
    try {
      const res = inWatchlist
        ? await api.removeWatchlist(accessToken, symKey)
        : await api.addWatchlist(accessToken, symKey, "主线核心");
      setWatchlist(res.groups, res.items);
      pushToast({
        title: inWatchlist ? `已移出自选：${kdata?.name || symKey}` : `已加入自选：${kdata?.name || symKey}`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "自选操作失败", description: String(err), tone: "danger" });
    }
  };

  const handleQuickPool = async () => {
    if (!accessToken) {
      openGuestAuthGate("登录后可将标的加入研选作战池并自动测算低吸与结构防守位");
      return;
    }
    setPooling(true);
    try {
      const pool = await api.addResearchPool(accessToken, [symKey], "看盘加入");
      setResearchPool(pool);
      const hit = pool.find((x) => x.symbol === symKey);
      pushToast({
        title: `已入池并完成量化风控评级：${kdata?.name || symKey}`,
        description: hit ? `${hit.ai_summary.grade_label} · ${hit.pattern_label}` : "可在「选股入池」页查看详解",
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "入池失败", description: String(err), tone: "danger" });
    } finally {
      setPooling(false);
    }
  };

  const handlePickPrice = async (mode: "trig" | "stop", px: number) => {
    if (mode === "trig") setCustomPrices({ trig: px, symbol: symKey, pinned: true });
    else setCustomPrices({ stop: px, symbol: symKey, pinned: true });
    setPickMode(null);

    if (accessToken && kdata) {
      try {
        await api.createMonitorRule(accessToken, {
          symbol: kdata.symbol,
          name: kdata.name,
          rule_type: mode === "trig" ? "PRICE_BELOW" : "STOP_LOSS",
          threshold: px,
          note: mode === "trig" ? "K线图上设定的低吸提醒" : "K线图上设定的止损预警",
        });
        const rules = await api.getMonitorRules(accessToken);
        setMonitorRules(rules);
        pushToast({
          title: `已创建${mode === "trig" ? "到价低吸" : "破位止损"}提醒`,
          description: `${kdata.name} @ ${fmtPrice(px)}`,
          tone: "success",
        });
        return;
      } catch {
        // fallback toast below
      }
    }
    pushToast({
      title: `已标注${mode === "trig" ? "低吸参考线" : "止损参考线"} ${fmtPrice(px)}`,
      tone: "info",
    });
  };

  return (
    <section className="flex min-w-0 flex-1 flex-col bg-app">
      {/* Row 1: Ultra-Crisp Stock Quote Header + Collapse Controls + Layout Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-2.5 py-2">
        <div className="flex flex-wrap items-center gap-2">
          {/* Left Sidebar Collapse Toggle */}
          <button
            type="button"
            onClick={toggleLeftPane}
            title={leftPaneCollapsed ? "展开左侧自选/强势栏" : "收起左侧自选/强势栏"}
            className="hidden h-7 w-7 items-center justify-center rounded-md border border-hairline bg-subtle/80 text-ink2 transition-colors hover:border-optic/50 hover:text-ink1 lg:flex"
          >
            {leftPaneCollapsed ? (
              <PanelLeftOpen className="h-3.5 w-3.5 text-optic" />
            ) : (
              <PanelLeftClose className="h-3.5 w-3.5" />
            )}
          </button>

          {previousView && previousView !== "watch" && (
            <button
              type="button"
              onClick={returnToPreviousView}
              className="flex items-center gap-1 rounded-md border border-optic/50 bg-optic/15 px-2 py-0.5 text-[11px] font-bold text-optic transition-colors hover:bg-optic hover:text-slate-950"
            >
              <ArrowLeft className="h-3 w-3" />
              返回{VIEW_LABELS[previousView]}
            </button>
          )}

          <div className="flex items-center gap-1.5">
            <h1 className="text-base font-bold text-ink1">{kdata?.name || symKey}</h1>
            <span className="font-mono-num text-xs text-ink2">
              {kdata?.code || symKey.split(".")[0]}
            </span>
            {kdata?.industry && (
              <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                {kdata.industry}
              </span>
            )}
          </div>

          <span
            key={flash ? `px-${symKey}-${flash.seq}` : `px-${symKey}`}
            className={`font-mono-num rounded px-1 text-xl font-bold ${
              livePct >= 0 ? "text-up" : "text-down"
            } ${flash ? (flash.dir === "up" ? "tick-flash-up" : "tick-flash-down") : ""}`}
          >
            {fmtPrice(livePrice)}
          </span>
          <span
            className={`font-mono-num rounded px-1.5 py-0.5 text-xs font-bold ${
              livePct >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
            }`}
          >
            {fmtPct(livePct)}
          </span>

          {kdata && chartLayoutMode === "single" && (
            <div className="hidden items-center gap-2.5 text-[11px] text-ink2 xl:flex">
              <span>
                今开 <b className="font-mono-num text-ink1">{fmtPrice(kdata.quote.open)}</b>
              </span>
              <span>
                高 <b className="font-mono-num text-up">{fmtPrice(kdata.quote.high)}</b>
              </span>
              <span>
                低 <b className="font-mono-num text-down">{fmtPrice(kdata.quote.low)}</b>
              </span>
              <span>
                量比 <b className="font-mono-num text-gold">{fmtRatio(kdata.quote.volMult)}</b>
              </span>
              <span>
                额 <b className="font-mono-num text-ink1">{kdata.quote.turnoverYi.toFixed(1)}亿</b>
              </span>
            </div>
          )}
        </div>

        {/* Action Buttons + Multi-Screen Mode + Focus Toggle */}
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {/* 3-State Multi-Screen Switcher (单图 / 双图对比 / 四宫格) */}
          <div className="flex items-center gap-0.5 rounded-md border border-hairline bg-subtle/80 p-0.5 text-[11px]">
            {LAYOUT_MODES.map((m) => {
              const active = chartLayoutMode === m.id;
              return (
                <button
                  key={m.id}
                  type="button"
                  title={m.title}
                  onClick={() => setChartLayoutMode(m.id)}
                  className={`flex items-center gap-1 rounded px-1.5 py-0.5 font-medium transition-colors ${
                    active
                      ? "bg-optic font-semibold text-slate-950"
                      : "text-ink2 hover:text-ink1"
                  }`}
                >
                  {m.id === "single" && <Square className="h-3 w-3" />}
                  {m.id === "dual" && <Columns2 className="h-3 w-3" />}
                  {m.id === "quad" && <Grid2x2 className="h-3 w-3" />}
                  <span className="hidden sm:inline">{m.label}</span>
                </button>
              );
            })}
          </div>

          <button
            type="button"
            onClick={toggleWatchlist}
            className={`flex items-center gap-1 whitespace-nowrap rounded-md border px-2 py-1 text-[11px] font-medium transition-colors ${
              inWatchlist
                ? "border-gold/50 bg-gold/10 text-gold"
                : "border-hairline bg-subtle text-ink1 hover:border-gold/50"
            }`}
          >
            <Star className={`h-3 w-3 ${inWatchlist ? "fill-gold" : ""}`} />
            {inWatchlist ? "已自选" : "+自选"}
          </button>

          <button
            type="button"
            disabled={pooling}
            onClick={handleQuickPool}
            className="hidden items-center gap-1 whitespace-nowrap rounded-md border border-hairline bg-subtle px-2 py-1 text-[11px] font-medium text-ink1 hover:border-optic/60 disabled:opacity-50 sm:flex"
          >
            <FolderPlus className="h-3 w-3 text-optic" />
            {pooling ? "分析中..." : "+入池"}
          </button>

          <button
            type="button"
            onClick={() => {
              if (rightPaneCollapsed) toggleRightPane();
              setRightTab("rules");
            }}
            className="hidden items-center gap-1 whitespace-nowrap rounded-md border border-hairline bg-subtle px-2 py-1 text-[11px] font-medium text-ink1 hover:border-optic/60 xl:flex"
          >
            <BellPlus className="h-3 w-3 text-gold" />
            设提醒
          </button>

          <button
            type="button"
            onClick={() => {
              if (!accessToken) {
                openGuestAuthGate("登录后即可开启个股 AI 诊股与盘后复盘副驾驶");
                return;
              }
              if (rightPaneCollapsed) toggleRightPane();
              setRightTab("copilot");
              onAskAgent(
                `请帮我全面诊断 ${kdata?.name || symKey} 当前的均线、量价、筹码分布与低吸买卖点`
              );
            }}
            className="flex items-center gap-1 whitespace-nowrap rounded-md bg-optic px-2.5 py-1 text-[11px] font-semibold text-slate-950 hover:opacity-90"
          >
            <Sparkles className="h-3 w-3" />
            AI 诊股
          </button>

          {/* Focus Mode (F) + Right Collapse Toggle */}
          <button
            type="button"
            onClick={toggleFocusMode}
            title={focusMode ? "退出专注看图模式 (F / Esc)" : "专注看图模式：一键收起两侧栏 (F)"}
            className={`hidden h-7 w-7 items-center justify-center rounded-md border transition-colors lg:flex ${
              focusMode
                ? "border-purpleWarn/60 bg-purpleWarn/20 text-purpleWarn"
                : "border-hairline bg-subtle/80 text-ink2 hover:border-optic/50 hover:text-ink1"
            }`}
          >
            {focusMode ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
          </button>

          <button
            type="button"
            onClick={toggleRightPane}
            title={rightPaneCollapsed ? "展开右侧 AI 副驾驶/情报栏" : "收起右侧 AI 副驾驶/情报栏"}
            className="hidden h-7 w-7 items-center justify-center rounded-md border border-hairline bg-subtle/80 text-ink2 transition-colors hover:border-optic/50 hover:text-ink1 lg:flex"
          >
            {rightPaneCollapsed ? (
              <PanelRightOpen className="h-3.5 w-3.5 text-optic" />
            ) : (
              <PanelRightClose className="h-3.5 w-3.5" />
            )}
          </button>
        </div>
      </div>

      {/* Row 2: Period + Multi-Year Range + Technical Indicator Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail px-3 py-1.5 text-[11px]">
        <div className="flex flex-wrap items-center gap-1">
          {PERIODS.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => setKlinePeriod(p.id)}
              className={`rounded px-2 py-0.5 font-medium transition-colors ${
                effectivePeriod === p.id
                  ? "bg-optic font-semibold text-slate-950"
                  : "text-ink2 hover:bg-subtle hover:text-ink1"
              }`}
            >
              {p.label}
            </button>
          ))}

          <div className="ml-1.5 flex items-center gap-0.5 border-l border-hairline pl-2">
            {RANGES.map((r) => (
              <button
                key={r.id}
                type="button"
                onClick={() => setKlineRange(r.id)}
                className={`rounded px-1.5 py-0.5 text-[10px] transition-colors ${
                  klineRange === r.id
                    ? "bg-subtle font-semibold text-ink1"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                {r.label}
              </button>
            ))}
            {kdata?.bar_count && chartLayoutMode === "single" ? (
              <span className="font-mono-num ml-1 hidden text-[10px] text-ink2/80 xl:inline">
                {kdata.bar_count}根
              </span>
            ) : null}
          </div>

          <button
            type="button"
            onClick={() => setKlineAdjustMode(klineAdjustMode === "qfq" ? "none" : "qfq")}
            title={
              klineAdjustMode === "qfq"
                ? "当前为前复权视图，消除除权除息缺口；点击切换不复权"
                : "当前为不复权视图；点击切换前复权"
            }
            className={`ml-1 rounded border px-1.5 py-0.5 text-[10px] font-medium transition-colors ${
              klineAdjustMode === "qfq"
                ? "border-gold/40 bg-gold/10 text-gold"
                : "border-hairline bg-subtle text-ink2 hover:text-ink1"
            }`}
          >
            {klineAdjustMode === "qfq" ? "前复权" : "不复权"}
          </button>

          {statusBadge && (
            <span
              className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${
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

          <button
            type="button"
            disabled={refreshing || loading}
            onClick={() => void handleManualRefresh()}
            title="强制刷新最新K线与收盘快照"
            className="flex items-center gap-1 rounded border border-hairline bg-subtle/80 px-1.5 py-0.5 text-[10px] text-ink2 transition-colors hover:border-optic/50 hover:text-ink1 disabled:opacity-50"
          >
            <RefreshCw className={`h-2.5 w-2.5 ${refreshing ? "animate-spin" : ""}`} />
            刷新
          </button>

          {kdata && chartLayoutMode === "single" && (
            <div className="font-mono-num ml-1.5 hidden items-center gap-2 border-l border-hairline pl-2 text-[10px] 2xl:flex">
              <span className="text-optic">MA5 {fmtPrice(kdata.quote.ma5)}</span>
              <span className="text-gold">MA10 {fmtPrice(kdata.quote.ma10)}</span>
              <span className="text-purpleWarn">MA20 {fmtPrice(kdata.quote.ma20)}</span>
              <span className="text-ink2">MA60 {fmtPrice(kdata.quote.ma60)}</span>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1">
            <button
              type="button"
              onClick={toggleMA}
              className={`rounded px-2 py-0.5 ${showMA ? "bg-subtle font-medium text-ink1" : "text-ink2"}`}
            >
              均线
            </button>
            <button
              type="button"
              onClick={() => setSubIndicator("vol")}
              className={`rounded px-2 py-0.5 ${
                subIndicator === "vol" ? "bg-subtle font-medium text-gold" : "text-ink2"
              }`}
            >
              成交量
            </button>
            <button
              type="button"
              onClick={() => setSubIndicator("macd")}
              className={`rounded px-2 py-0.5 ${
                subIndicator === "macd" ? "bg-subtle font-medium text-optic" : "text-ink2"
              }`}
            >
              MACD
            </button>

            {chartLayoutMode === "single" && (
              <>
                <button
                  type="button"
                  onClick={toggleChip}
                  className={`rounded px-2 py-0.5 ${
                    showChip ? "bg-gold/15 font-medium text-gold" : "text-ink2"
                  }`}
                >
                  筹码分布
                </button>
                <button
                  type="button"
                  onClick={toggleBoll}
                  className={`rounded px-2 py-0.5 ${
                    showBoll ? "bg-purpleWarn/15 font-medium text-purpleWarn" : "text-ink2"
                  }`}
                >
                  布林带
                </button>
                {effectivePeriod === "day" && (
                  <button
                    type="button"
                    onClick={toggleKlineMarkers}
                    title="在日K蜡烛图上直接标记历次涨停、炸板与龙虎真席买卖日"
                    className={`flex items-center gap-1 rounded px-2 py-0.5 transition-colors ${
                      showKlineMarkers
                        ? "bg-gold/15 font-semibold text-gold"
                        : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    <Dna className="h-3 w-3" />
                    游资基因
                  </button>
                )}

                <span className="mx-1 h-3 w-px bg-hairline" />

                <button
                  type="button"
                  onClick={toggleRiskSandbox}
                  title="展开多头红盈绿亏风险收益带与智能算仓手数工具"
                  className={`flex items-center gap-1 rounded px-2 py-0.5 font-medium transition-colors ${
                    showRiskSandbox
                      ? "bg-up/20 font-semibold text-up ring-1 ring-up/40"
                      : "text-ink1 hover:bg-subtle"
                  }`}
                >
                  <Calculator className="h-3 w-3 text-up" />
                  盈亏沙盘
                </button>

                <button
                  type="button"
                  onClick={() => openDrillModal({ symbol: symKey, mode: "target" })}
                  title="用真实历史 K 线遮住右侧进行 A 股 T+1 盲测练盘"
                  className="flex items-center gap-1 rounded border border-purpleWarn/40 bg-purpleWarn/10 px-2 py-0.5 font-semibold text-purpleWarn transition-colors hover:bg-purpleWarn hover:text-slate-950"
                >
                  <History className="h-3 w-3" />
                  时光机练盘
                </button>

                <span className="mx-1 hidden h-3 w-px bg-hairline xl:inline-block" />

                <button
                  type="button"
                  onClick={() => setPickMode(pickMode === "trig" ? null : "trig")}
                  className={`hidden items-center gap-1 rounded px-2 py-0.5 xl:flex ${
                    pickMode === "trig"
                      ? "bg-gold font-semibold text-slate-950"
                      : "text-gold hover:bg-gold/10"
                  }`}
                >
                  <Crosshair className="h-3 w-3" />
                  低吸线
                </button>
                <button
                  type="button"
                  onClick={() => setPickMode(pickMode === "stop" ? null : "stop")}
                  className={`hidden items-center gap-1 rounded px-2 py-0.5 xl:flex ${
                    pickMode === "stop"
                      ? "bg-down font-semibold text-white"
                      : "text-down hover:bg-down/10"
                  }`}
                >
                  <Crosshair className="h-3 w-3" />
                  止损线
                </button>
              </>
            )}
          </div>
      </div>

      {/* Compact Inline Price Position Ruler when viewing Single Chart (One-Chart #5) */}
      {chartLayoutMode === "single" && kdata && (() => {
        const planItem = researchPool.find((p) => p.symbol.toUpperCase() === symKey);
        const peakChip =
          kdata.chip_bins && kdata.chip_bins.length > 0
            ? kdata.chip_bins.reduce((best, cur) => (cur.weight > best.weight ? cur : best), kdata.chip_bins[0]).price
            : undefined;
        const px = liveTicks[symKey]?.price ?? kdata.quote.price;
        const strikeLow = planItem?.strike_low ?? (customTrigPrice > 0 ? Number((customTrigPrice * 0.985).toFixed(2)) : Number((kdata.quote.ma5 * 0.985).toFixed(2)));
        const strikeHigh = planItem?.strike_high ?? (customTrigPrice > 0 ? Number((customTrigPrice * 1.01).toFixed(2)) : Number((kdata.quote.ma5 * 1.01).toFixed(2)));
        const stopP = planItem?.stop_price ?? (customStopPrice > 0 ? customStopPrice : Number((kdata.quote.ma10 * 0.96).toFixed(2)));
        const targetP = planItem?.target_price ?? (customTargetPrice > 0 ? customTargetPrice : Number((px * 1.15).toFixed(2)));
        if (px <= 0 || stopP <= 0) return null;
        return (
          <div className="border-b border-hairline bg-panel/80 px-3 py-1.5">
            <PriceRulerBar
              compact
              name={kdata.name}
              price={px}
              stopPrice={stopP}
              strikeLow={strikeLow}
              strikeHigh={strikeHigh}
              targetPrice={targetP}
              ma5={kdata.quote.ma5}
              ma10={kdata.quote.ma10}
              peakChip={peakChip}
            />
          </div>
        );
      })()}

      {/* Main Chart Body: Single Hero OR Dual Strength Compare OR Quad Dragon Monitor */}
      {chartLayoutMode === "single" ? (
        <div className="relative min-h-[420px] flex-1">
          {loading && !kdata ? (
            <div className="h-full p-3">
              <ChartSkeleton heightClass="h-full min-h-[380px]" label="正在加载真实多周期 K 线与筹码分布" />
            </div>
          ) : !kdata && loadError ? (
            <div className="flex h-full min-h-[380px] flex-col items-center justify-center gap-2 p-6 text-center">
              <div className="text-xs font-semibold text-up">行情加载受阻</div>
              <div className="text-[11px] text-ink2">{loadError}</div>
              <button
                type="button"
                onClick={() => void handleManualRefresh()}
                className="inline-flex items-center gap-1 rounded border border-optic/50 bg-optic/10 px-3 py-1 text-[11px] font-medium text-optic hover:bg-optic/20"
              >
                <RefreshCw className="h-3 w-3" />
                立即重试
              </button>
            </div>
          ) : kdata && kdata.bars.length === 0 ? (
            <div className="flex h-full min-h-[380px] flex-col items-center justify-center gap-2 p-6 text-center">
              <div className="text-xs font-semibold text-ink1">
                暂无 {kdata.name || symKey} 的可用K线数据
              </div>
              <div className="text-[11px] text-ink2">
                {kdata.stale_reason === "b_share_unsupported"
                  ? "暂不支持B股历史K线查询"
                  : "当前数据源未就绪或该标的暂缺真实历史快照"}
              </div>
              <button
                type="button"
                onClick={() => void handleManualRefresh()}
                className="inline-flex items-center gap-1 rounded border border-optic/50 bg-optic/10 px-3 py-1 text-[11px] font-medium text-optic hover:bg-optic/20"
              >
                <RefreshCw className="h-3 w-3" />
                刷新行情
              </button>
            </div>
          ) : kdata ? (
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
                trigPrice={customTrigPrice}
                stopPrice={customStopPrice}
                targetPrice={customTargetPrice}
                showRiskSandbox={showRiskSandbox}
                markers={markerData?.markers ?? []}
                showMarkers={showKlineMarkers}
                onSelectMarker={(m) => setSelectedMarker(m)}
                pickMode={pickMode}
                opticTheme={opticTheme}
                liveTick={tick}
                onPickPrice={handlePickPrice}
              />
              {effectivePeriod === "day" && showKlineMarkers && (
                <KlineMarkerCard
                  payload={markerData}
                  selectedMarker={selectedMarker}
                  onSelectMarker={setSelectedMarker}
                />
              )}
              {showRiskSandbox && (
                <RiskSandboxCard
                  kdata={kdata}
                  onClose={() => setShowRiskSandbox(false)}
                />
              )}
            </>
          ) : null}
        </div>
      ) : (
        <MultiChartMonitor />
      )}
    </section>
  );
}
