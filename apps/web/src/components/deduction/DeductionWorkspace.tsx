"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  ClipboardList,
  Crown,
  GitBranch,
  ImageDown,
  LockKeyhole,
  Network,
  ShieldAlert,
  TrendingUp,
  Users,
  Wrench,
} from "lucide-react";
import { PanelCardSkeleton } from "@/components/shared/SkeletonLoader";
import { TradingCalendarPicker } from "@/components/shared/TradingCalendarPicker";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { persistSopPicks } from "@/lib/sopSync";
import { exportDailyReviewPoster } from "@/lib/reviewPosterExport";
import type { QuickViewQueueContext, ReviewLeftTab } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload } from "@/types/terminal";
import { DiffusionMapPanel } from "./DiffusionMapPanel";
import { DragonTigerPanel } from "./DragonTigerPanel";
import { EmotionCycleBanner } from "./EmotionCycleBanner";
import { HotmoneyFlowMapPanel } from "./HotmoneyFlowMapPanel";
import { HotmoneyHoldingsPanel } from "./HotmoneyHoldingsPanel";
import { MainlineHeightPanel } from "./MainlineHeightPanel";
import { NoodleWarningPanel } from "./NoodleWarningPanel";
import { ReviewCockpitDrawer, type ReviewCockpitTab } from "./ReviewCockpitDrawer";

type ReviewPrimaryTab = "overview" | "hotmoney" | "noodle";
type OverviewSubTab = "mainline" | "diffusion";
type HotmoneySubTab = "holdings" | "lhb" | "flow";

function primaryForLeftTab(tab: ReviewLeftTab): ReviewPrimaryTab {
  if (tab === "noodle") return "noodle";
  if (tab === "holdings" || tab === "lhb" || tab === "flow" || tab === "seats") {
    return "hotmoney";
  }
  return "overview";
}

export function DeductionWorkspace() {
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const slots = useTerminalStore((s) => s.slots);
  const tradeLogs = useTerminalStore((s) => s.tradeLogs);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const jumpToThemeSector = useTerminalStore((s) => s.jumpToThemeSector);
  const setMarketMoodStage = useTerminalStore((s) => s.setMarketMoodStage);
  const leftTab = useTerminalStore((s) => s.reviewLeftTab);
  const setLeftTab = useTerminalStore((s) => s.setReviewLeftTab);
  const rightTab = useTerminalStore((s) => s.reviewRightTab);
  const setRightTab = useTerminalStore((s) => s.setReviewRightTab);
  const reviewRightCollapsed = useTerminalStore((s) => s.reviewRightCollapsed);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const [overrideIso, setOverrideIso] = useState<string | null>(null);
  const [panoramic, setPanoramic] = useState<HotmoneyReviewPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadSeq, setReloadSeq] = useState(0);
  const [diffusionFocusTheme, setDiffusionFocusTheme] = useState<string | null>(null);
  const [cockpitOpen, setCockpitOpen] = useState(false);
  const prevCollapsedRef = useRef(reviewRightCollapsed);

  useEffect(() => {
    if (prevCollapsedRef.current !== reviewRightCollapsed) {
      prevCollapsedRef.current = reviewRightCollapsed;
      setCockpitOpen((o) => !o);
    }
  }, [reviewRightCollapsed]);

  const curDay = rollingDays[dayIdx] ?? rollingDays[rollingDays.length - 1];
  const storeDate = curDay?.iso || "2026-11-27";
  const tradeDate = overrideIso || storeDate;

  useEffect(() => {
    setOverrideIso(null);
  }, [dayIdx]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setLoadError(null);
    api
      .hotmoneyReview(tradeDate)
      .then((res) => {
        if (!alive) return;
        setPanoramic(res);
        setLoadError(null);
        setMarketMoodStage(res.emotion_header.stage_key);
      })
      .catch((err) => {
        if (!alive) return;
        setLoadError(err instanceof Error && err.message ? err.message : "复盘数据加载失败，请稍后重试");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [tradeDate, reloadSeq, setMarketMoodStage]);

  const handleSelectDateFromCycle = (iso: string) => {
    const idx = rollingDays.findIndex((d) => d.iso === iso);
    if (idx >= 0) {
      setOverrideIso(null);
      setDayIdx(idx);
    } else {
      setOverrideIso(iso);
    }
  };

  const handleAddToPlan = async (sym: string, name: string) => {
    const clean = sym.toUpperCase();
    if (!accessToken) {
      openGuestAuthGate("登录后可将复盘标的加入明日计划与研选作战池并云端同步");
      return;
    }
    try {
      const pool = await api.addResearchPool(accessToken, [clean], "盘后复盘加入");
      setResearchPool(pool);
      if (sopPicks.includes(clean)) {
        pushToast({ title: `${name} 已在明日计划与作战池中`, tone: "info" });
        return;
      }
      await persistSopPicks(accessToken, [...sopPicks, clean]);
      pushToast({
        title: `已加入「明日计划」与作战池：${name}`,
        description: "已同步保存至你的交易账本，随时点右上角调仓位",
        tone: "success",
      });
    } catch (err) {
      pushToast({
        title: "加入明日计划失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    }
  };

  const openCockpit = (tab: ReviewCockpitTab) => {
    setRightTab(tab);
    setCockpitOpen(true);
  };

  const primaryTab = primaryForLeftTab(leftTab);
  const overviewSub: OverviewSubTab = leftTab === "diffusion" ? "diffusion" : "mainline";
  const hotmoneySub: HotmoneySubTab =
    leftTab === "lhb" ? "lhb" : leftTab === "flow" ? "flow" : "holdings";

  const activeSlotCount = slots.filter((s) => Boolean(s.symbol)).length;
  const maxBoard = panoramic?.emotion_header.pulse_metrics.max_board ?? curDay?.ceil ?? 0;
  const lhbHighConf = panoramic?.dragon_tiger.summary_stats.high_conf_traders_count ?? 0;
  const brokenCnt = panoramic?.noodle_warnings.noodle_stats.broken_count ?? 0;
  const dtCnt = panoramic?.noodle_warnings.noodle_stats.dt_count ?? 0;
  const noodleBadge = brokenCnt + dtCnt > 0 ? `${brokenCnt}炸/${dtCnt}跌` : null;

  const topTabs: UnderlineTabItem<ReviewPrimaryTab>[] = [
    {
      key: "overview",
      label: "大盘情绪与主线",
      icon: <Crown className="h-3.5 w-3.5" />,
      badge: maxBoard > 0 ? `${maxBoard}板` : null,
      tone: "up",
    },
    {
      key: "hotmoney",
      label: "游资持仓与龙虎榜",
      icon: <TrendingUp className="h-3.5 w-3.5" />,
      badge: lhbHighConf > 0 ? `${lhbHighConf}真` : null,
      tone: "gold",
    },
    {
      key: "noodle",
      label: "大面避雷",
      icon: <ShieldAlert className="h-3.5 w-3.5" />,
      badge: noodleBadge,
      tone: "purple",
    },
  ];

  const handleChangePrimary = (tab: ReviewPrimaryTab) => {
    if (tab === "noodle") {
      setLeftTab("noodle");
      return;
    }
    if (tab === "hotmoney") {
      if (leftTab !== "holdings" && leftTab !== "lhb" && leftTab !== "flow") {
        setLeftTab("holdings");
      }
      return;
    }
    if (leftTab !== "mainline" && leftTab !== "diffusion") {
      setLeftTab("mainline");
    }
  };

  return (
    <div className="flex min-h-full min-h-0 w-full flex-col bg-app lg:h-full lg:overflow-hidden">
      {/* Minimalist Top Bar: 3 Primary Perspectives + On-Demand Plan/Toolbox Triggers */}
      <UnderlineTabs
        ariaLabel="游资复盘主视角切换"
        items={topTabs}
        activeKey={primaryTab}
        onChange={handleChangePrimary}
        className="shrink-0 bg-panel px-4"
        rightSlot={
          <div className="flex flex-wrap items-center gap-1.5 py-1.5">
            <TradingCalendarPicker align="right" />

            {loading && (
              <span className="hidden text-[11px] text-optic xl:inline">推演 {tradeDate} 中...</span>
            )}

            <button
              type="button"
              onClick={() => openCockpit("plan")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-optic px-3 py-1 text-[11.5px] font-bold text-slate-950 transition-opacity hover:opacity-90"
            >
              <ClipboardList className="h-3.5 w-3.5" />
              明日计划
              {sopPicks.length > 0 && (
                <span className="font-mono-num rounded bg-slate-950/15 px-1 text-[10px]">
                  {sopPicks.length}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => openCockpit("slots")}
              title="复盘工具箱：盯盘仓位 / 交割账本 / 复盘剪藏"
              className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-subtle px-2.5 py-1 text-[11px] font-semibold text-ink1 transition-colors hover:border-optic"
            >
              <Wrench className="h-3.5 w-3.5 text-gold" />
              工具箱
              {(activeSlotCount > 0 || tradeLogs.length > 0) && (
                <span className="font-mono-num rounded bg-panel px-1 text-[9.5px] text-gold">
                  {activeSlotCount + tradeLogs.length}
                </span>
              )}
            </button>

            {panoramic && (
              <button
                type="button"
                onClick={() => {
                  exportDailyReviewPoster(
                    panoramic,
                    sopPicks,
                    opticTheme,
                    useTerminalStore.getState().colorScheme
                  );
                  pushToast({
                    title: "已导出《游资复盘战报》高清图",
                    description: `PGC游资复盘战报_${panoramic.trade_date}.png`,
                    tone: "success",
                  });
                }}
                title="一键生成高清《游资复盘战报》PNG 海报"
                aria-label="导出复盘战报"
                className="rounded-lg border border-gold/50 bg-gold/12 p-1.5 text-gold transition-colors hover:bg-gold hover:text-slate-950"
              >
                <ImageDown className="h-3.5 w-3.5" />
              </button>
            )}

            {!authUser && (
              <button
                type="button"
                onClick={() => openGuestAuthGate("登录后可永久保存明日计划与交易账本")}
                className="inline-flex items-center gap-1 rounded-lg border border-optic/50 bg-optic/10 px-2 py-1 text-[11px] font-semibold text-optic hover:bg-optic/20"
              >
                <LockKeyhole className="h-3 w-3" />
                登录
              </button>
            )}
          </div>
        }
      />

      {/* Body */}
      {primaryTab === "overview" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {panoramic && (
            <EmotionCycleBanner
              data={panoramic.emotion_header}
              selectedIso={tradeDate}
              onSelectDate={handleSelectDateFromCycle}
              compact
            />
          )}

          {/* Clean Sub-Switch Bar for Mainline vs Diffusion */}
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-hairline bg-panel/60 px-4 py-1.5 text-xs">
            <div className="flex items-center gap-1 rounded-md border border-hairline bg-subtle p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setLeftTab("mainline")}
                className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-semibold transition-colors ${
                  overviewSub === "mainline"
                    ? "bg-panel text-up shadow-sm"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                <Crown className="h-3.5 w-3.5" />
                主线与最高标
              </button>
              <button
                type="button"
                onClick={() => setLeftTab("diffusion")}
                className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-semibold transition-colors ${
                  overviewSub === "diffusion"
                    ? "bg-panel text-gold shadow-sm"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                <GitBranch className="h-3.5 w-3.5" />
                发酵扩散图
              </button>
            </div>
            <span className="text-[11px] text-ink2">
              {overviewSub === "mainline"
                ? "多日真主线拆解与空间龙梯队接力，点个股原地看 K 线"
                : "母主线向细分补涨与低位潜伏标的扩散推演"}
            </span>
          </div>

          {!panoramic ? (
            <div className="flex-1 overflow-y-auto p-4">
              {loadError ? (
                <div className="mx-auto max-w-md rounded-xl border border-statusDanger/35 bg-statusDanger/10 p-5 text-center text-xs text-statusDanger">
                  <div className="font-semibold">{loadError}</div>
                  <button
                    type="button"
                    onClick={() => setReloadSeq((n) => n + 1)}
                    className="mt-3 rounded-lg border border-statusDanger/50 px-3 py-1 font-semibold hover:bg-statusDanger hover:text-white"
                  >
                    重新加载
                  </button>
                </div>
              ) : (
                <PanelCardSkeleton cards={3} label="正在汇总情绪脉搏、真主线与最高标梯度..." />
              )}
            </div>
          ) : overviewSub === "mainline" ? (
            <MainlineHeightPanel
              mainlines={panoramic.mainline_and_height.mainlines}
              spaceDragons={panoramic.mainline_and_height.height_battle.space_dragons}
              yesterdayFeedback={panoramic.mainline_and_height.height_battle.yesterday_high_feedback}
              brokenBoardWatch={panoramic.broken_board_watch ?? []}
              ladderGaps={panoramic.mainline_and_height.height_battle.ladder_gaps}
              gapAlert={panoramic.mainline_and_height.height_battle.gap_alert}
              relayDifficulty={panoramic.mainline_and_height.height_battle.relay_difficulty}
              relayVerdict={panoramic.mainline_and_height.height_battle.relay_verdict}
              sopPicks={sopPicks}
              onSelectStock={(sym, queueCtx?: QuickViewQueueContext) => openQuickView(sym, queueCtx)}
              onAddToPlan={handleAddToPlan}
              onJumpTheme={jumpToThemeSector}
              onJumpDiffusion={(themeName) => {
                setDiffusionFocusTheme(themeName);
                setLeftTab("diffusion");
              }}
            />
          ) : (
            <DiffusionMapPanel
              data={
                panoramic.diffusion_map ?? {
                  trade_date: panoramic.trade_date,
                  summary: {
                    parent_count: 0,
                    branch_count: 0,
                    igniting_count: 0,
                    lurking_count: 0,
                    climax_count: 0,
                    lurk_stock_count: 0,
                  },
                  parent_nodes: [],
                  branch_nodes: [],
                  stock_nodes: [],
                  links: [],
                }
              }
              initialFocusTheme={diffusionFocusTheme}
              onConsumedFocusTheme={() => setDiffusionFocusTheme(null)}
              rightCollapsed
              onToggleRight={() => openCockpit("plan")}
              sopPicks={sopPicks}
              onSelectStock={(sym, queueItems) =>
                openQuickView(sym, {
                  title: "发酵扩散细分标的",
                  items:
                    queueItems && queueItems.length > 0
                      ? queueItems
                      : (panoramic.diffusion_map?.stock_nodes ?? []).map((s) => ({
                          symbol: s.symbol,
                          name: s.name,
                          tag: `${s.role}`,
                        })),
                })
              }
              onAddToPlan={handleAddToPlan}
            />
          )}
        </div>
      )}

      {primaryTab === "hotmoney" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel/60 px-4 py-1.5 text-xs">
            <div className="flex items-center gap-1 rounded-md border border-hairline bg-subtle p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setLeftTab("holdings")}
                className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-semibold transition-colors ${
                  hotmoneySub === "holdings"
                    ? "bg-panel text-gold shadow-sm"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                <TrendingUp className="h-3.5 w-3.5" />
                游资持仓榜
              </button>
              <button
                type="button"
                onClick={() => setLeftTab("lhb")}
                className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-semibold transition-colors ${
                  hotmoneySub === "lhb"
                    ? "bg-panel text-optic shadow-sm"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                <Users className="h-3.5 w-3.5" />
                当日龙虎榜验真
              </button>
              <button
                type="button"
                onClick={() => setLeftTab("flow")}
                className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-semibold transition-colors ${
                  hotmoneySub === "flow"
                    ? "bg-panel text-gold shadow-sm"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                <Network className="h-3.5 w-3.5" />
                一图看游资
              </button>
            </div>

            <Link
              href="/agent?mode=kol"
              className="inline-flex items-center gap-1 text-[11px] font-semibold text-optic hover:underline"
            >
              查看游资与博主胜率榜
              <ArrowUpRight className="h-3 w-3" />
            </Link>
          </div>

          {hotmoneySub === "holdings" ? (
            <HotmoneyHoldingsPanel
              sopPicks={sopPicks}
              onSelectStock={(sym, queueCtx) => openQuickView(sym, queueCtx)}
              onAddToPlan={handleAddToPlan}
            />
          ) : !panoramic ? (
            <div className="flex-1 overflow-y-auto p-4">
              <PanelCardSkeleton cards={3} label="正在加载当日龙虎榜四维验真与资金图谱..." />
            </div>
          ) : hotmoneySub === "lhb" ? (
            <DragonTigerPanel
              data={panoramic.dragon_tiger}
              sopPicks={sopPicks}
              onSelectStock={(sym) =>
                openQuickView(sym, {
                  title: "龙虎榜验真标的",
                  items: panoramic.dragon_tiger.listed_stocks.map((s) => ({
                    symbol: s.symbol,
                    name: s.name,
                    tag: s.structure_tag,
                  })),
                })
              }
              onAddToPlan={handleAddToPlan}
            />
          ) : (
            <HotmoneyFlowMapPanel
              data={panoramic.flow_map}
              emotionHeader={panoramic.emotion_header}
              onSelectStock={(sym) =>
                openQuickView(sym, {
                  title: "一图看游资标的",
                  items: panoramic.flow_map.stock_nodes.map((s) => ({
                    symbol: s.symbol,
                    name: s.name,
                    tag: s.structure_tag || undefined,
                  })),
                })
              }
              onAddToPlan={handleAddToPlan}
            />
          )}
        </div>
      )}

      {primaryTab === "noodle" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {!panoramic ? (
            <div className="flex-1 overflow-y-auto p-4">
              <PanelCardSkeleton cards={3} label="正在扫描炸板回撤、跌停核按钮与高位风险..." />
            </div>
          ) : (
            <NoodleWarningPanel
              data={panoramic.noodle_warnings}
              sopPicks={sopPicks}
              onAddToPlan={handleAddToPlan}
              onSelectStock={(sym) =>
                openQuickView(sym, {
                  title: "大面避雷清单",
                  items: [
                    ...panoramic.noodle_warnings.broken_boards.map((s) => ({
                      symbol: s.symbol,
                      name: s.name,
                      tag: `炸板 · ${s.risk_tag}`,
                    })),
                    ...panoramic.noodle_warnings.limit_downs_and_nukes.map((s) => ({
                      symbol: s.symbol,
                      name: s.name,
                      tag: `核按钮 · ${s.risk_tag}`,
                    })),
                    ...panoramic.noodle_warnings.deep_retrace_traps.map((s) => ({
                      symbol: s.symbol,
                      name: s.name,
                      tag: `冲高回撤 ${s.drawdown_pct.toFixed(1)}%`,
                    })),
                  ],
                })
              }
            />
          )}
        </div>
      )}

      {/* On-Demand Right Slide-Over Cockpit Drawer */}
      <ReviewCockpitDrawer
        open={cockpitOpen}
        activeTab={rightTab as ReviewCockpitTab}
        tradeDate={tradeDate}
        playScript={panoramic?.play_script ?? null}
        sopCount={sopPicks.length}
        activeSlotCount={activeSlotCount}
        tradeLogCount={tradeLogs.length}
        onOpenChange={setCockpitOpen}
        onChangeTab={(t) => setRightTab(t)}
        onAddToPlan={handleAddToPlan}
      />
    </div>
  );
}
