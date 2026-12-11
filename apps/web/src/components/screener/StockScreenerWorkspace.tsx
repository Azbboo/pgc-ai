"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  Activity,
  LayoutGrid,
  PanelRightClose,
  PanelRightOpen,
  RefreshCw,
  ShieldAlert,
  Sunrise,
  Table2,
  Target,
  Trophy,
  X,
} from "lucide-react";
import { ChartSkeleton, TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { fmtPrice } from "@/lib/formatters";
import { isAshareIntradayWindow } from "@/lib/klineHelpers";
import { kolApi } from "@/lib/kolApi";
import type { SectorLevelKey } from "@/lib/sectorResonanceApi";
import { persistSopPicks } from "@/lib/sopSync";
import {
  useAuthStore,
  useTerminalStore,
  type QuickViewQueueContext,
} from "@/stores/useTerminalStore";
import type {
  KolBatchBadgeItem,
  ResearchPoolItem,
  StrategyArenaPayload,
  StrategyArenaSelectionId,
  StrategyId,
} from "@/types/terminal";
import { CallAuctionWorkspace } from "./CallAuctionWorkspace";
import { FirstBoardLiveStrip } from "./FirstBoardLiveStrip";
import { ResearchPoolSidebar } from "./ResearchPoolSidebar";
import { ScreenerQuadrantChart } from "./ScreenerQuadrantChart";
import { ScreenerResultsTable, type ScreenerSortCol } from "./ScreenerResultsTable";
import { StrategyBriefBar } from "./StrategyBriefBar";
import { StrategyNavSidebar } from "./StrategyNavSidebar";
import { StrategyPlaybookDrawer } from "./StrategyPlaybookDrawer";

const StrategyEvolutionPanel = dynamic(
  () => import("./StrategyEvolutionPanel").then((m) => m.StrategyEvolutionPanel),
  { ssr: false }
);

type ScreenerWorkspaceMode = "auction" | "radar" | "evolution";
type RadarDisplayMode = "split" | "chart" | "table";

function isMorningAuctionFocusWindow(): boolean {
  const now = new Date();
  const utcMs = now.getTime() + now.getTimezoneOffset() * 60_000;
  const cn = new Date(utcMs + 8 * 3600_000);
  const day = cn.getDay();
  if (day === 0 || day === 6) return false;
  const mins = cn.getHours() * 60 + cn.getMinutes();
  return mins >= 8 * 60 + 30 && mins <= 10 * 60;
}

export function StockScreenerWorkspace() {
  const router = useRouter();
  const accessToken = useAuthStore((s) => s.accessToken);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const openDualCompare = useTerminalStore((s) => s.openDualCompare);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const researchPool = useTerminalStore((s) => s.researchPool);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const setCustomPrices = useTerminalStore((s) => s.setCustomPrices);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const [mode, setMode] = useState<ScreenerWorkspaceMode>(() =>
    isMorningAuctionFocusWindow() ? "auction" : "radar"
  );
  const [displayMode, setDisplayMode] = useState<RadarDisplayMode>("split");
  const [navCollapsed, setNavCollapsed] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [poolCollapsed, setPoolCollapsed] = useState(() => isMorningAuctionFocusWindow());
  const preWidePoolCollapsedRef = useRef<boolean | null>(
    isMorningAuctionFocusWindow() ? false : null
  );
  const [playbookOpen, setPlaybookOpen] = useState(false);

  const handleModeChange = useCallback(
    (nextMode: ScreenerWorkspaceMode) => {
      const curIsWide = mode === "evolution" || mode === "auction";
      const nextIsWide = nextMode === "evolution" || nextMode === "auction";
      if (nextIsWide && !curIsWide) {
        preWidePoolCollapsedRef.current = poolCollapsed;
        setPoolCollapsed(true);
      } else if (!nextIsWide && curIsWide) {
        if (preWidePoolCollapsedRef.current !== null) {
          setPoolCollapsed(preWidePoolCollapsedRef.current);
          preWidePoolCollapsedRef.current = null;
        }
      }
      setMode(nextMode);
    },
    [mode, poolCollapsed]
  );

  const [selectionId, setSelectionId] = useState<StrategyArenaSelectionId>("r08_weak_to_strong");
  const [arena, setArena] = useState<StrategyArenaPayload | null>(null);
  const [arenaError, setArenaError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const reqSeqRef = useRef(0);

  const [selectedSyms, setSelectedSyms] = useState<string[]>([]);
  const [analyzing, setAnalyzing] = useState(false);
  const [reanalyzing, setReanalyzing] = useState(false);
  const [auditingPool, setAuditingPool] = useState(false);
  const [sortCol, setSortCol] = useState<ScreenerSortCol>("score");
  const [sortAsc, setSortAsc] = useState(false);

  const [drillSector, setDrillSector] = useState<{ code: string; level: SectorLevelKey; name?: string } | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    const sec = sp.get("sector")?.trim();
    const lv = (sp.get("level")?.trim().toUpperCase() || "CONCEPT") as SectorLevelKey;
    const nm = sp.get("name")?.trim() || undefined;
    if (sec) {
      const validLevel: SectorLevelKey =
        lv === "INDUSTRY" || lv === "CONCEPT" || lv === "SUPER" ? lv : "CONCEPT";
      setDrillSector({ code: sec, level: validLevel, name: nm });
      setSelectionId("sector_resonance_trend");
      setMode("radar");
    }
  }, []);

  const handleClearDrillSector = useCallback(() => {
    setDrillSector(null);
    router.replace("/screener");
  }, [router]);

  const toggleSortCol = (col: ScreenerSortCol) => {
    if (sortCol === col) {
      setSortAsc((prev) => !prev);
    } else {
      setSortCol(col);
      setSortAsc(false);
    }
  };

  const fetchPool = useCallback(() => {
    api
      .getResearchPool(accessToken)
      .then((res) => setResearchPool(res))
      .catch(() => {});
  }, [accessToken, setResearchPool]);

  const fetchArena = useCallback(
    (opts?: { silent?: boolean; refresh?: boolean }) => {
      const seq = ++reqSeqRef.current;
      const silent = Boolean(opts?.silent);
      if (silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
        setSelectedSyms([]);
      }
      setArenaError(null);
      api
        .strategyArena(selectionId, undefined, {
          refresh: opts?.refresh,
          sector_code: drillSector?.code,
          sector_level: drillSector?.level,
        })
        .then((res) => {
          if (seq === reqSeqRef.current) {
            setArena(res);
            setArenaError(null);
          }
        })
        .catch((err) => {
          if (seq === reqSeqRef.current) {
            setArenaError(err instanceof Error && err.message ? err.message : "选股赛马数据加载失败，请点击刷新重试");
          }
        })
        .finally(() => {
          if (seq === reqSeqRef.current) {
            setLoading(false);
            setRefreshing(false);
          }
        });
    },
    [selectionId, drillSector?.code, drillSector?.level]
  );

  useEffect(() => {
    fetchPool();
  }, [fetchPool]);

  useEffect(() => {
    fetchArena();
  }, [fetchArena]);

  useEffect(() => {
    if (mode !== "radar") return;
    let alive = true;
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      if (!isAshareIntradayWindow()) return;
      const seq = reqSeqRef.current;
      api
        .strategyArena(selectionId, undefined, {
          sector_code: drillSector?.code,
          sector_level: drillSector?.level,
        })
        .then((res) => {
          if (alive && seq === reqSeqRef.current) setArena(res);
        })
        .catch(() => {});
    }, 20_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [mode, selectionId, drillSector?.code, drillSector?.level]);

  const toggleSelect = (sym: string) => {
    setSelectedSyms((prev) =>
      prev.includes(sym) ? prev.filter((x) => x !== sym) : [...prev, sym]
    );
  };

  const activeStrategySummary =
    selectionId === "resonance"
      ? null
      : (arena?.strategies.find((s) => s.strategy_id === selectionId) ?? null);

  const evolutionFocusStrategy: StrategyId =
    selectionId === "resonance" ? "r08_weak_to_strong" : selectionId;

  const handleAddToBattlePlan = async (
    symbols: string[],
    customLabel?: string,
    customStrategyId?: string
  ) => {
    if (symbols.length === 0) return;
    if (!accessToken) {
      openGuestAuthGate("登录后可将策略筛选标的加入研选作战池并自动测算低吸与止损位");
      return;
    }
    setAnalyzing(true);
    try {
      const stratName = customLabel || arena?.selected_strategy.name || "选股策略";
      const updated = await api.addResearchPool(accessToken, symbols, stratName, {
        source_strategy: customStrategyId || selectionId,
      });
      setResearchPool(updated);
      const merged = Array.from(
        new Set([...sopPicks, ...symbols.map((s) => s.toUpperCase())])
      ).slice(0, 15);
      await persistSopPicks(accessToken, merged);
      setSelectedSyms([]);
      pushToast({
        title: `已加入「明日作战池」并完成量化风控评级 (${symbols.length} 只)`,
        description: "已同步至盘后明日计划，点「同步盯盘」可一键挂低吸与止损提醒",
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "加入作战池失败", description: String(err), tone: "danger" });
    } finally {
      setAnalyzing(false);
    }
  };

  const handleReanalyze = async () => {
    if (!accessToken) {
      openGuestAuthGate("登录后可按最新行情重评作战池标的");
      return;
    }
    setReanalyzing(true);
    try {
      const updated = await api.reanalyzeResearchPool(accessToken);
      setResearchPool(updated);
      pushToast({ title: "已按最新行情重评全部作战标的", tone: "success" });
    } catch (err) {
      pushToast({ title: "重评失败", description: String(err), tone: "danger" });
    } finally {
      setReanalyzing(false);
    }
  };

  const handleAuditPool = async () => {
    if (!accessToken) {
      openGuestAuthGate("登录后可对个人作战池标的执行次日实盘验真");
      return;
    }
    setAuditingPool(true);
    try {
      const res = await api.auditBattlePlan(accessToken);
      setResearchPool(res.items);
      pushToast({
        title:
          res.audited > 0
            ? `已完成 ${res.audited} 只作战标的次日实盘验真`
            : "当前作战标的待下一个交易日收盘后验真",
        tone: res.audited > 0 ? "success" : "info",
      });
    } catch (err) {
      pushToast({ title: "作战池验真失败", description: String(err), tone: "danger" });
    } finally {
      setAuditingPool(false);
    }
  };

  const handleUpdatePlannedPct = async (item: ResearchPoolItem, pct: number) => {
    if (!accessToken) {
      openGuestAuthGate("登录后可调整作战池单票计划仓位");
      return;
    }
    try {
      const updated = await api.updateBattlePlanMeta(accessToken, item.symbol, {
        planned_pct: pct,
      });
      setResearchPool(updated);
    } catch {
      // ignore
    }
  };

  const handleDeletePool = async (poolId: string, name: string) => {
    if (!accessToken) {
      openGuestAuthGate("登录后可管理研选作战池标的");
      return;
    }
    try {
      const updated = await api.deleteResearchPool(accessToken, poolId);
      setResearchPool(updated);
      pushToast({ title: `已移出作战池：${name}`, tone: "info" });
    } catch {
      // ignore
    }
  };

  const handleTransitionPool = async (
    item: ResearchPoolItem,
    action: "CONFIRM_ENTRY" | "MARK_EXITED" | "ELIMINATE" | "RESET_WATCH"
  ) => {
    if (!accessToken) {
      openGuestAuthGate("登录后可记录研选池入场、持仓防守与淘汰状态");
      return;
    }
    try {
      const updated = await api.transitionResearchPool(accessToken, item.pool_id, {
        action,
        entry_price: action === "CONFIRM_ENTRY" ? item.ai_summary.price || undefined : undefined,
        mount_defense_alert: action === "CONFIRM_ENTRY",
      });
      setResearchPool(updated);
      const actionMsg: Record<typeof action, string> = {
        CONFIRM_ENTRY: `${item.name} 已转入持仓防守并挂载结构防守预警`,
        MARK_EXITED: `${item.name} 已标记止盈/止损了结`,
        ELIMINATE: `${item.name} 已转入观察淘汰`,
        RESET_WATCH: `${item.name} 已恢复观察等待买点`,
      };
      pushToast({ title: actionMsg[action], tone: action === "CONFIRM_ENTRY" ? "success" : "info" });
    } catch (err) {
      pushToast({
        title: "状态更新失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    }
  };

  const handleSyncWatchAndAlerts = async (item: ResearchPoolItem) => {
    if (!accessToken) {
      openGuestAuthGate("登录后可一键推入看盘「今日作战」分组并挂载低吸+止损提醒");
      return;
    }
    try {
      const wl = await api.addWatchlist(accessToken, item.symbol, "今日作战");
      setWatchlist(wl.groups, wl.items);
      await api.createMonitorRule(accessToken, {
        symbol: item.symbol,
        name: item.name,
        rule_type: "PRICE_BELOW",
        threshold: item.strike_high,
        note: `作战低吸提醒（${fmtPrice(item.strike_low)}~${fmtPrice(item.strike_high)}）`,
      });
      await api.createMonitorRule(accessToken, {
        symbol: item.symbol,
        name: item.name,
        rule_type: "STOP_LOSS",
        threshold: item.stop_price,
        note: "作战纪律止损预警",
      });
      const [rules, updatedPool] = await Promise.all([
        api.getMonitorRules(accessToken),
        api.updateBattlePlanMeta(accessToken, item.symbol, {
          alerts_mounted: true,
          plan_status: "READY",
        }),
      ]);
      setMonitorRules(rules);
      setResearchPool(updatedPool);
      pushToast({
        title: `已打通看盘与提醒：${item.name}`,
        description: `已入「今日作战」自选 · 低吸 ≤ ${fmtPrice(item.strike_high)} · 止损 ≤ ${fmtPrice(item.stop_price)}`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "同步盯盘失败", description: String(err), tone: "danger" });
    }
  };

  const handleInspectBattleStock = (item: ResearchPoolItem, queue: QuickViewQueueContext) => {
    setCustomPrices({
      trig: Number(((item.strike_low + item.strike_high) / 2).toFixed(2)),
      stop: item.stop_price,
      target: item.target_price,
      symbol: item.symbol,
      pinned: true,
    });
    selectStock(item.symbol, true, queue);
  };

  const inPoolSet = new Set(researchPool.map((p) => p.symbol));

  const items = useMemo(() => {
    const copy = [...(arena?.items ?? [])];
    copy.sort((a, b) => {
      const va = a[sortCol] ?? 0;
      const vb = b[sortCol] ?? 0;
      return sortAsc ? va - vb : vb - va;
    });
    return copy;
  }, [arena?.items, sortCol, sortAsc]);

  const arenaQueue: QuickViewQueueContext = {
    title: arena?.selected_strategy.name || "策略选股",
    items: items.map((x) => ({
      symbol: x.symbol,
      name: x.name,
      tag: `${x.grade}级 · ${x.signal_tag}`,
    })),
  };

  const [kolBadges, setKolBadges] = useState<Record<string, KolBatchBadgeItem>>({});
  const itemSymbolsKey = useMemo(() => items.map((x) => x.symbol).join(","), [items]);

  useEffect(() => {
    if (!itemSymbolsKey) {
      setKolBadges({});
      return;
    }
    let cancelled = false;
    kolApi
      .batchStockBadges(itemSymbolsKey.split(","), 7, accessToken)
      .then((res) => {
        if (!cancelled) setKolBadges(res.badges || {});
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [itemSymbolsKey, accessToken]);

  const strategyCountLabel = arena?.strategies.length ?? 15;

  return (
    <div className="flex flex-col bg-app lg:h-full lg:min-h-0 lg:flex-row lg:overflow-hidden">
      <section className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <UnderlineTabs
          className="bg-panel px-4"
          ariaLabel="选股工作台模式"
          activeKey={mode}
          onChange={handleModeChange}
          items={[
            {
              key: "auction",
              label: "09:25 竞价选股",
              icon: <Sunrise className="h-3.5 w-3.5 text-gold" />,
              tone: "gold",
            },
            {
              key: "radar",
              label: `今日选股雷达（${strategyCountLabel}策略）`,
              icon: <Target className="h-3.5 w-3.5 text-optic" />,
              tone: "optic",
            },
            {
              key: "evolution",
              label: "战绩验真与策略进化",
              icon: <Trophy className="h-3.5 w-3.5 text-gold" />,
              badge: (arena?.pending_proposals ?? 0) > 0 ? arena!.pending_proposals : null,
              tone: "gold",
            },
          ]}
          rightSlot={
            <div className="flex flex-wrap items-center gap-2 py-1 text-xs">
              {arena && (
                <span
                  title={arena.emotion.today_banner}
                  className="hidden items-center gap-1.5 rounded-md border border-gold/40 bg-gold/10 px-2 py-0.5 text-[11px] font-semibold text-gold xl:inline-flex"
                >
                  <span>
                    {arena.emotion.stage_label} {arena.emotion.temp}°
                  </span>
                  <span className="font-mono-num text-ink2">· 仓≤{arena.emotion.position_cap_pct}%</span>
                </span>
              )}

              {mode === "radar" && (
                <div className="flex items-center gap-2 border-r border-hairline pr-2 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setDisplayMode("split")}
                    className={`flex items-center gap-1 border-b-2 pb-0.5 transition-colors ${
                      displayMode === "split"
                        ? "border-optic font-semibold text-optic"
                        : "border-transparent text-ink2 hover:text-ink1"
                    }`}
                  >
                    <LayoutGrid className="h-3 w-3" />
                    图+表
                  </button>
                  <button
                    type="button"
                    onClick={() => setDisplayMode("chart")}
                    className={`flex items-center gap-1 border-b-2 pb-0.5 transition-colors ${
                      displayMode === "chart"
                        ? "border-optic font-semibold text-optic"
                        : "border-transparent text-ink2 hover:text-ink1"
                    }`}
                  >
                    <Activity className="h-3 w-3" />
                    战略象限图
                  </button>
                  <button
                    type="button"
                    onClick={() => setDisplayMode("table")}
                    className={`flex items-center gap-1 border-b-2 pb-0.5 transition-colors ${
                      displayMode === "table"
                        ? "border-optic font-semibold text-optic"
                        : "border-transparent text-ink2 hover:text-ink1"
                    }`}
                  >
                    <Table2 className="h-3 w-3" />
                    明细表
                  </button>
                </div>
              )}

              {mode === "radar" && (
                <button
                  type="button"
                  disabled={loading || refreshing}
                  onClick={() => fetchArena({ silent: true, refresh: true })}
                  className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic/60"
                >
                  <RefreshCw className={`h-3 w-3 ${loading || refreshing ? "animate-spin" : ""}`} />
                  刷新
                </button>
              )}

              <button
                type="button"
                onClick={() => setPoolCollapsed((c) => !c)}
                className="hidden items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink2 hover:border-optic/60 hover:text-ink1 lg:flex"
              >
                {poolCollapsed ? (
                  <>
                    <PanelRightOpen className="h-3.5 w-3.5 text-optic" />
                    作战池({researchPool.length})
                  </>
                ) : (
                  <>
                    <PanelRightClose className="h-3.5 w-3.5" />
                    收起作战池
                  </>
                )}
              </button>
            </div>
          }
        />

        {mode === "auction" ? (
          <CallAuctionWorkspace
            onSelectStock={(sym) => selectStock(sym, true)}
            onAddToPool={(sym, stratLabel) =>
              void handleAddToBattlePlan([sym], stratLabel, "auction_hunter")
            }
          />
        ) : mode === "evolution" ? (
          <StrategyEvolutionPanel
            initialFocusStrategy={evolutionFocusStrategy}
            currentEmotionStage={arena?.emotion?.stage_key ?? null}
            arenaStrategies={arena?.strategies}
            onEvolutionChanged={() => {
              fetchArena();
              fetchPool();
            }}
          />
        ) : (
          <div className="flex min-h-0 flex-1 overflow-hidden">
            {(!navCollapsed || mobileNavOpen) && (
              <StrategyNavSidebar
                strategies={arena?.strategies ?? []}
                categories={arena?.categories}
                resonanceSummary={arena?.resonance_summary}
                selectedId={selectionId}
                mobileOpen={mobileNavOpen}
                onCloseMobile={() => setMobileNavOpen(false)}
                onCollapseDesktop={() => setNavCollapsed(true)}
                onSelect={(id) => setSelectionId(id)}
              />
            )}

            <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
              {arena && (
                <StrategyBriefBar
                  arena={arena}
                  selectionId={selectionId}
                  activeSummary={activeStrategySummary}
                  itemCount={items.length}
                  selectedCount={selectedSyms.length}
                  analyzing={analyzing}
                  navCollapsed={navCollapsed}
                  onExpandNav={() => setNavCollapsed(false)}
                  onOpenMobileNav={() => setMobileNavOpen(true)}
                  onOpenPlaybook={() => setPlaybookOpen(true)}
                  onGoEvolution={() => handleModeChange("evolution")}
                  onBatchAdd={() => void handleAddToBattlePlan(selectedSyms)}
                />
              )}

              {arena && (
                <div className="shrink-0 border-b border-hairline/60 bg-rail/60 px-3.5 py-1.5">
                  <FirstBoardLiveStrip
                    strategyId={selectionId}
                    tradeDate={arena.trade_date}
                    liveStatus={arena.live_status}
                    brokenAlerts={arena.broken_alerts}
                    onSelectStock={(sym) => selectStock(sym, true, arenaQueue)}
                  />
                </div>
              )}

              {drillSector && (
                <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-optic/35 bg-optic/10 px-3.5 py-1.5 text-[11px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-optic px-1.5 py-0.5 text-[10px] font-bold text-slate-950">
                      限定板块
                    </span>
                    <span className="font-bold text-ink1">
                      {arena?.sector_scope?.sector_name || drillSector.name || drillSector.code}
                    </span>
                    {arena?.sector_scope && (
                      <span className="font-mono-num text-[10.5px] text-ink2">
                        策略命中 <b className="text-up">{arena.sector_scope.strategy_matched_count}</b> 只 · 板块全量打分展示{" "}
                        <b className="text-ink1">{arena.sector_scope.total_returned}</b> / {arena.sector_scope.member_count} 只
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={handleClearDrillSector}
                    className="inline-flex items-center gap-1 rounded border border-optic/40 bg-panel px-2 py-0.5 text-[10.5px] font-medium text-optic hover:bg-optic hover:text-slate-950"
                  >
                    清除板块限定
                    <X className="h-3 w-3" />
                  </button>
                </div>
              )}

              {arena && arena.emotion.stage_blocked && selectionId !== "resonance" && (
                <div className="flex shrink-0 items-center gap-2 border-b border-gold/40 bg-gold/10 px-3.5 py-2 text-[11px] text-gold">
                  <ShieldAlert className="h-4 w-4 shrink-0" />
                  <div className="min-w-0 leading-snug">
                    <span className="font-bold">情绪空仓保护期 · 仅作盘面观摩：</span>
                    <span>
                      当前处于「{arena.emotion.stage_label}期」，已触发本策略情绪空仓护栏
                      {arena.emotion.blocked_stage_labels && arena.emotion.blocked_stage_labels.length > 0
                        ? `（屏蔽：${arena.emotion.blocked_stage_labels.join(" / ")}）`
                        : ""}
                      ，以下标的仅供复盘观察，不建议实盘出手。
                    </span>
                  </div>
                </div>
              )}

              <div className="flex-1 space-y-3 overflow-y-auto p-3">
                {arenaError && !arena ? (
                  <div className="mx-auto max-w-md rounded-xl border border-statusDanger/35 bg-statusDanger/10 p-5 text-center text-xs text-statusDanger">
                    <div className="font-semibold">{arenaError}</div>
                    <button
                      type="button"
                      onClick={() => fetchArena({ refresh: true })}
                      className="mt-3 rounded-lg border border-statusDanger/50 px-3 py-1 font-semibold hover:bg-statusDanger hover:text-white"
                    >
                      重新加载
                    </button>
                  </div>
                ) : loading && !arena ? (
                  <div className="space-y-3">
                    <ChartSkeleton
                      heightClass="h-[260px]"
                      label="正在扫描全市场 5,500+ 只 A 股真实量价与资金记录"
                    />
                    <TableRowsSkeleton rows={6} cols={5} />
                  </div>
                ) : (
                  <>
                    {(displayMode === "split" || displayMode === "chart") && arena && (
                      <ScreenerQuadrantChart
                        items={items}
                        quadrant={arena.selected_strategy.quadrant}
                        strategyName={arena.selected_strategy.name}
                        opticTheme={opticTheme}
                        inPoolSet={inPoolSet}
                        tall={displayMode === "chart"}
                        onSelectStock={(sym) => selectStock(sym, true, arenaQueue)}
                        onAddBattlePlan={(sym) => void handleAddToBattlePlan([sym])}
                      />
                    )}

                    {(displayMode === "split" || displayMode === "table") && (
                      <ScreenerResultsTable
                        items={items}
                        selectedSyms={selectedSyms}
                        inPoolSet={inPoolSet}
                        analyzing={analyzing}
                        sortCol={sortCol}
                        sortAsc={sortAsc}
                        arenaQueue={arenaQueue}
                        kolBadges={kolBadges}
                        onToggleSort={toggleSortCol}
                        onToggleSelect={toggleSelect}
                        onSelectStock={selectStock}
                        onOpenContextMenu={openStockContextMenu}
                        onOpenDualCompare={openDualCompare}
                        onOpenDrill={(symbol) => openDrillModal({ symbol, mode: "target" })}
                        onAddBattlePlan={(syms) => void handleAddToBattlePlan(syms)}
                      />
                    )}
                  </>
                )}
              </div>
            </div>
          </div>
        )}
      </section>

      {!poolCollapsed && (
        <ResearchPoolSidebar
          researchPool={researchPool}
          positionCapPct={arena?.emotion.position_cap_pct ?? 70}
          auditingPool={auditingPool}
          reanalyzing={reanalyzing}
          onAuditPool={() => void handleAuditPool()}
          onReanalyze={() => void handleReanalyze()}
          onInspectStock={handleInspectBattleStock}
          onUpdatePlannedPct={(item, pct) => void handleUpdatePlannedPct(item, pct)}
          onSyncWatchAndAlerts={(item) => void handleSyncWatchAndAlerts(item)}
          onTransitionPool={(item, act) => void handleTransitionPool(item, act)}
          onDeletePool={(id, nm) => void handleDeletePool(id, nm)}
          onOpenContextMenu={openStockContextMenu}
        />
      )}

      {arena && (
        <StrategyPlaybookDrawer
          open={playbookOpen}
          arena={arena}
          activeSummary={activeStrategySummary}
          onClose={() => setPlaybookOpen(false)}
          onGoEvolution={() => handleModeChange("evolution")}
        />
      )}
    </div>
  );
}
