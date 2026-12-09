"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  LayoutGrid,
  PanelRightClose,
  PanelRightOpen,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Sunrise,
  Table2,
  Target,
  Trophy,
} from "lucide-react";
import { ChartSkeleton, TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { kolApi } from "@/lib/kolApi";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { isAshareIntradayWindow } from "@/lib/klineHelpers";
import {
  useAuthStore,
  useTerminalStore,
  type QuickViewQueueContext,
} from "@/stores/useTerminalStore";
import type {
  KolBatchBadgeItem,
  ResearchPoolItem,
  StrategyArenaPayload,
  StrategyId,
} from "@/types/terminal";
import { CallAuctionWorkspace } from "./CallAuctionWorkspace";
import { FirstBoardLiveStrip } from "./FirstBoardLiveStrip";
import { ResearchPoolSidebar } from "./ResearchPoolSidebar";
import { ScreenerQuadrantChart } from "./ScreenerQuadrantChart";
import { ScreenerResultsTable, type ScreenerSortCol } from "./ScreenerResultsTable";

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

function suitabilityPillClass(tone: "up" | "gold" | "optic" | "down") {
  if (tone === "up") return "bg-up/15 text-up border-up/40";
  if (tone === "gold") return "bg-gold/15 text-gold border-gold/40";
  if (tone === "down") return "bg-down/15 text-down border-down/40";
  return "bg-optic/15 text-optic border-optic/40";
}

export function StockScreenerWorkspace() {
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
  const setSopFields = useTerminalStore((s) => s.setSopFields);
  const setCustomPrices = useTerminalStore((s) => s.setCustomPrices);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [mode, setMode] = useState<ScreenerWorkspaceMode>(() =>
    isMorningAuctionFocusWindow() ? "auction" : "radar"
  );
  const [displayMode, setDisplayMode] = useState<RadarDisplayMode>("split");
  const [poolCollapsed, setPoolCollapsed] = useState(false);
  const [strategyId, setStrategyId] = useState<StrategyId>("r08_weak_to_strong");
  const [arena, setArena] = useState<StrategyArenaPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const reqSeqRef = useRef(0);

  const [selectedSyms, setSelectedSyms] = useState<string[]>([]);
  const [analyzing, setAnalyzing] = useState(false);
  const [reanalyzing, setReanalyzing] = useState(false);
  const [auditingPool, setAuditingPool] = useState(false);
  const [sortCol, setSortCol] = useState<ScreenerSortCol>("score");
  const [sortAsc, setSortAsc] = useState(false);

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
      api
        .strategyArena(strategyId, undefined, { refresh: opts?.refresh })
        .then((res) => {
          if (seq === reqSeqRef.current) {
            setArena(res);
          }
        })
        .catch(() => {})
        .finally(() => {
          if (seq === reqSeqRef.current) {
            setLoading(false);
            setRefreshing(false);
          }
        });
    },
    [strategyId]
  );

  useEffect(() => {
    fetchPool();
  }, [fetchPool]);

  useEffect(() => {
    fetchArena();
  }, [fetchArena]);

  // Silent 20s intraday auto-refresh during A-share trading hours (09:15~15:05 CST)
  useEffect(() => {
    if (mode !== "radar") return;
    let alive = true;
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      if (!isAshareIntradayWindow()) return;
      const seq = reqSeqRef.current;
      api
        .strategyArena(strategyId)
        .then((res) => {
          if (alive && seq === reqSeqRef.current) {
            setArena(res);
          }
        })
        .catch(() => {});
    }, 20_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [mode, strategyId]);

  const toggleSelect = (sym: string) => {
    setSelectedSyms((prev) =>
      prev.includes(sym) ? prev.filter((x) => x !== sym) : [...prev, sym]
    );
  };

  const activeStrategySummary =
    arena?.strategies.find((s) => s.strategy_id === strategyId) ?? null;

  const handleAddToBattlePlan = async (
    symbols: string[],
    customLabel?: string,
    customStrategyId?: string
  ) => {
    if (symbols.length === 0) return;
    setAnalyzing(true);
    try {
      const stratName = customLabel || arena?.selected_strategy.name || "选股策略";
      const updated = await api.addResearchPool(accessToken, symbols, stratName, {
        source_strategy: customStrategyId || strategyId,
      });
      setResearchPool(updated);
      const merged = Array.from(
        new Set([...sopPicks, ...symbols.map((s) => s.toUpperCase())])
      ).slice(0, 15);
      setSopFields({ sopPicks: merged });
      setSelectedSyms([]);
      pushToast({
        title: `已加入「明日作战池」并完成 AI 分级 (${symbols.length} 只)`,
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
    try {
      const updated = await api.deleteResearchPool(accessToken, poolId);
      setResearchPool(updated);
      pushToast({ title: `已移出作战池：${name}`, tone: "info" });
    } catch {
      // ignore
    }
  };

  const handleSyncWatchAndAlerts = async (item: ResearchPoolItem) => {
    if (!accessToken) {
      redirectToLogin("登录后可一键推入看盘「今日作战」分组并挂载低吸+止损提醒");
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
    });
    selectStock(item.symbol, true, queue);
  };

  const inPoolSet = new Set(researchPool.map((p) => p.symbol));

  const items = useMemo(() => {
    const raw = arena?.items ?? [];
    const copy = [...raw];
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

  return (
    <div className="flex flex-col bg-app lg:h-full lg:min-h-0 lg:flex-row lg:overflow-hidden">
      <section className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <UnderlineTabs
          className="bg-panel px-4"
          ariaLabel="选股工作台模式"
          activeKey={mode}
          onChange={setMode}
          items={[
            {
              key: "auction",
              label: "09:25 竞价选股",
              icon: <Sunrise className="h-3.5 w-3.5 text-gold" />,
              tone: "gold",
            },
            {
              key: "radar",
              label: "今日选股雷达（11策略）",
              icon: <Target className="h-3.5 w-3.5 text-optic" />,
              tone: "optic",
            },
            {
              key: "evolution",
              label: "战绩验真与 AI 进化",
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

              <button
                type="button"
                disabled={loading || refreshing}
                onClick={() => fetchArena({ silent: true, refresh: true })}
                className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic/60"
              >
                <RefreshCw className={`h-3 w-3 ${loading || refreshing ? "animate-spin" : ""}`} />
                刷新
              </button>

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
            initialFocusStrategy={strategyId}
            onEvolutionChanged={() => {
              fetchArena();
              fetchPool();
            }}
          />
        ) : (
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            <div className="shrink-0 space-y-2 border-b border-hairline bg-rail px-3.5 py-2">
              <div className="grid grid-cols-2 divide-y divide-hairline border-b border-hairline sm:grid-cols-4 sm:divide-x sm:divide-y-0 2xl:grid-cols-6">
                {(arena?.strategies ?? []).map((st) => {
                  const active = st.strategy_id === strategyId;
                  return (
                    <button
                      key={st.strategy_id}
                      type="button"
                      onClick={() => setStrategyId(st.strategy_id)}
                      className={`-mb-px flex flex-col justify-between border-b-2 px-2.5 py-1.5 text-left transition-colors ${
                        active
                          ? "border-b-optic bg-optic/8"
                          : "border-b-transparent hover:bg-subtle/60"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1.5">
                        <span className="truncate text-[11.5px] font-bold text-ink1">{st.short_name}</span>
                        <span
                          className={`shrink-0 rounded border px-1 py-0.5 text-[9px] font-bold ${suitabilityPillClass(
                            st.suit_tone
                          )}`}
                        >
                          {st.suitability}
                        </span>
                      </div>
                      <div className="font-mono-num mt-1 flex items-center justify-between text-[10px]">
                        <span className="text-ink2">
                          胜 <b className="text-ink1">{st.win_rate.toFixed(0)}%</b> · {st.version_tag}
                        </span>
                        <span className={st.avg_close_pct >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                          {fmtPct(st.avg_close_pct)}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>

              {activeStrategySummary && (
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-bold text-ink1">
                      {activeStrategySummary.name}（{activeStrategySummary.version_tag}）
                    </span>
                    <button
                      type="button"
                      onClick={() => setMode("evolution")}
                      className="font-mono-num flex items-center gap-2 rounded border border-hairline bg-panel px-2 py-0.5 text-[10.5px] hover:border-optic"
                    >
                      <span>验真 {activeStrategySummary.verified_picks} 笔</span>
                      <span>
                        给肉 <b className="text-gold">{activeStrategySummary.meat_rate.toFixed(0)}%</b>
                      </span>
                      <span>
                        大面{" "}
                        <b className={activeStrategySummary.big_noodle_rate >= 22 ? "text-down" : "text-ink1"}>
                          {activeStrategySummary.big_noodle_rate.toFixed(1)}%
                        </b>
                      </span>
                      <span className="font-sans font-semibold text-optic">战绩进化 ➔</span>
                    </button>
                  </div>

                  <div className="flex items-center gap-2">
                    <span className="font-mono-num text-ink2">
                      命中 <b className="text-ink1">{items.length}</b> 只
                    </span>
                    <button
                      type="button"
                      disabled={selectedSyms.length === 0 || analyzing}
                      onClick={() => void handleAddToBattlePlan(selectedSyms)}
                      className="flex items-center gap-1 rounded bg-optic px-2.5 py-1 text-[11px] font-semibold text-slate-950 hover:opacity-90 disabled:opacity-40"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      {analyzing
                        ? "AI 分级中..."
                        : selectedSyms.length > 0
                        ? `批量加入明日作战 (${selectedSyms.length})`
                        : "勾选加入明日作战"}
                    </button>
                  </div>
                </div>
              )}

              {activeStrategySummary?.is_observation_demoted && (
                <div className="flex items-center gap-1.5 rounded border border-gold/45 bg-gold/10 px-2.5 py-1 text-[11px] text-gold">
                  <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                  <span>
                    {activeStrategySummary.observation_warning ||
                      "该策略近期回测已退居观察位，建议优先关注主线分歧弱转强与早盘竞价战法。"}
                  </span>
                </div>
              )}

              {arena?.emotion.stage_blocked && (
                <div className="flex items-center gap-1.5 rounded border border-down/45 bg-down/10 px-2.5 py-1 text-[11px] text-down">
                  <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                  <span>
                    当前策略已开启「{arena.emotion.stage_label}期自动空仓保护」：下方候选仅供盘后观察复盘，不建议实盘重仓出手。
                  </span>
                </div>
              )}

              {arena && (
                <FirstBoardLiveStrip
                  strategyId={strategyId}
                  tradeDate={arena.trade_date}
                  liveStatus={arena.live_status}
                  brokenAlerts={arena.broken_alerts}
                  onSelectStock={(sym) => selectStock(sym, true, arenaQueue)}
                />
              )}
            </div>

            <div className="flex-1 space-y-3 overflow-y-auto p-3">
              {loading && !arena ? (
                <div className="space-y-3">
                  <ChartSkeleton heightClass="h-[260px]" label="正在扫描全市场 5,500+ 只 A 股真实量价与资金记录" />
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
          onDeletePool={(id, nm) => void handleDeletePool(id, nm)}
          onOpenContextMenu={openStockContextMenu}
        />
      )}
    </div>
  );
}
