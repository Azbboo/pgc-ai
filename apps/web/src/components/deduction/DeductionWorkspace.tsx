"use client";

import { useEffect, useState, type CSSProperties } from "react";
import {
  ClipboardList,
  ClipboardPaste,
  Compass,
  Crown,
  ImageDown,
  LockKeyhole,
  Network,
  PanelRightClose,
  PanelRightOpen,
  Radio,
  Scale,
  ShieldAlert,
  Users,
} from "lucide-react";
import { api } from "@/lib/api";
import { exportDailyReviewPoster } from "@/lib/reviewPosterExport";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useTerminalStore, type QuickViewQueueContext, useAuthStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload } from "@/types/terminal";
import { PanelCardSkeleton, SkeletonBlock } from "@/components/shared/SkeletonLoader";
import { SplitResizer } from "@/components/shared/SplitResizer";
import { TradingCalendarPicker } from "@/components/shared/TradingCalendarPicker";
import { AuctionJudgePanel } from "./AuctionJudgePanel";
import { DragonTigerPanel } from "./DragonTigerPanel";
import { EmotionCycleBanner } from "./EmotionCycleBanner";
import { ForumClipWorkspace } from "./ForumClipWorkspace";
import { HotmoneyFlowMapPanel } from "./HotmoneyFlowMapPanel";
import { MainlineHeightPanel } from "./MainlineHeightPanel";
import { NoodleWarningPanel } from "./NoodleWarningPanel";
import { PositionSlotTracker } from "./PositionSlotTracker";
import { SOPWizard } from "./SOPWizard";
import { TradeMirrorLedger } from "./TradeMirrorLedger";

/**
 * Hot-Money & Veteran Retail Trader Post-Market Review Workstation:
 * - Zone 1 (Top Bar): Trading Calendar Picker + Selected-Day Quick Market Pulse
 * - Zone 2 (Left Main Screen):
 *     * Permanent Top Strip: 6-Stage Emotion Cycle + Tactile Feel Tiles + Clickable 15-Day Mini Bars
 *     * 3 Focused Sub-Tabs: 「主线与最高标」「龙虎榜游资」「大面避雷」 (Locked Viewport, Zero Page Scroll)
 * - Zone 3 (Right 4-Tab Action Cockpit): 「明日计划」「竞价推演」「盯盘计划」「交割账本」
 */
export function DeductionWorkspace() {
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const setSopFields = useTerminalStore((s) => s.setSopFields);
  const slots = useTerminalStore((s) => s.slots);
  const tradeLogs = useTerminalStore((s) => s.tradeLogs);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const jumpToThemeSector = useTerminalStore((s) => s.jumpToThemeSector);
  const setMarketMoodStage = useTerminalStore((s) => s.setMarketMoodStage);
  const reviewRightCollapsed = useTerminalStore((s) => s.reviewRightCollapsed);
  const toggleReviewRight = useTerminalStore((s) => s.toggleReviewRight);
  const reviewRightWidth = useTerminalStore((s) => s.reviewRightWidth);
  const setReviewRightWidth = useTerminalStore((s) => s.setReviewRightWidth);
  const resetPaneWidths = useTerminalStore((s) => s.resetPaneWidths);
  const leftTab = useTerminalStore((s) => s.reviewLeftTab);
  const setLeftTab = useTerminalStore((s) => s.setReviewLeftTab);
  const rightTab = useTerminalStore((s) => s.reviewRightTab);
  const setRightTab = useTerminalStore((s) => s.setReviewRightTab);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [overrideIso, setOverrideIso] = useState<string | null>(null);
  const [panoramic, setPanoramic] = useState<HotmoneyReviewPayload | null>(null);
  const [loading, setLoading] = useState(false);

  const curDay = rollingDays[dayIdx] ?? rollingDays[rollingDays.length - 1];
  const storeDate = curDay?.iso || "2026-11-27";
  const tradeDate = overrideIso || storeDate;

  // Clear local override whenever user explicitly changes date via Top TradingCalendarPicker
  useEffect(() => {
    setOverrideIso(null);
  }, [dayIdx]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    api
      .hotmoneyReview(tradeDate)
      .then((res) => {
        if (!alive) return;
        setPanoramic(res);
        setMarketMoodStage(res.emotion_header.stage_key);
      })
      .catch(() => {})
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [tradeDate, setMarketMoodStage]);

  const handleSelectDateFromCycle = (iso: string) => {
    const idx = rollingDays.findIndex((d) => d.iso === iso);
    if (idx >= 0) {
      setOverrideIso(null);
      setDayIdx(idx);
    } else {
      setOverrideIso(iso);
    }
  };

  const handleAddToPlan = (sym: string, name: string) => {
    const clean = sym.toUpperCase();
    // Unify into Battle Plan pool so next-day Watchlist "作战" tab & Screener stay in sync
    api
      .addResearchPool(accessToken, [clean], "盘后复盘加入")
      .then((pool) => setResearchPool(pool))
      .catch(() => {});
    if (sopPicks.includes(clean)) {
      pushToast({ title: `${name} 已同步至统一明日作战池与复盘计划`, tone: "info" });
      setRightTab("plan");
      return;
    }
    setSopFields({ sopPicks: [...sopPicks, clean] });
    setRightTab("plan");
    pushToast({
      title: `已加入「明日作战池」与博弈计划：${name}`,
      description: "已同步至看盘左侧「作战」页签并自动计算低吸与止损标尺",
      tone: "success",
    });
  };

  const activeSlotCount = slots.filter((s) => Boolean(s.symbol)).length;
  const lhbStats = panoramic?.dragon_tiger.summary_stats;
  const noodleStats = panoramic?.noodle_warnings.noodle_stats;
  const maxBoard = panoramic?.emotion_header.pulse_metrics.max_board ?? curDay?.ceil ?? 0;

  return (
    <div className="flex flex-col bg-app lg:h-[calc(100vh-44px)] lg:overflow-hidden">
      {/* ZONE 1: Clean Top Daily Review Bar (Deduplicated from TopWorkstationBar) */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-4 py-2 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <span className="font-bold text-ink1">游资盘后复盘台</span>
          <TradingCalendarPicker align="left" />

          {panoramic && (
            <span className="rounded-md border border-gold/40 bg-gold/10 px-2 py-0.5 text-[10.5px] font-semibold text-gold">
              {panoramic.emotion_header.stage_label} · {panoramic.emotion_header.pulse_metrics.feel_tag}
            </span>
          )}

          {loading && (
            <span className="text-[10.5px] text-optic">正在推演 {tradeDate} 全盘博弈...</span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {panoramic && (
            <button
              type="button"
              onClick={() => {
                exportDailyReviewPoster(panoramic, sopPicks, opticTheme);
                pushToast({
                  title: `已导出《游资复盘战报》高清图`,
                  description: `PGC游资复盘战报_${panoramic.trade_date}.png`,
                  tone: "success",
                });
              }}
              title="一键生成 2 倍高清暗房风格《当日游资复盘战报》PNG 海报"
              className="flex items-center gap-1 rounded-md border border-gold/50 bg-gold/15 px-2.5 py-1 text-[11px] font-bold text-gold transition-colors hover:bg-gold hover:text-slate-950"
            >
              <ImageDown className="h-3.5 w-3.5" />
              导出复盘战报
            </button>
          )}

          {!authUser && (
            <button
              type="button"
              onClick={() => redirectToLogin("登录后可永久保存复盘计划、五格盯盘计划与交易纠偏账本")}
              className="flex items-center gap-1.5 rounded-md border border-optic/50 bg-optic/10 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic/20"
            >
              <LockKeyhole className="h-3 w-3" />
              登录同步计划
            </button>
          )}

          <button
            type="button"
            onClick={toggleReviewRight}
            title={reviewRightCollapsed ? "展开右侧明日计划与操盘驾驶舱 (F)" : "收起右侧栏专注看复盘全图 (F)"}
            className="hidden items-center gap-1 rounded-md border border-hairline bg-subtle/80 px-2 py-1 text-[11px] font-medium text-ink2 transition-colors hover:border-optic/50 hover:text-ink1 lg:flex"
          >
            {reviewRightCollapsed ? (
              <>
                <PanelRightOpen className="h-3.5 w-3.5 text-optic" />
                展开操盘舱
              </>
            ) : (
              <>
                <PanelRightClose className="h-3.5 w-3.5" />
                收起右侧
              </>
            )}
          </button>
        </div>
      </div>

      {/* ZONE 2 & ZONE 3: Left Hot-Money Panoramic Screen + Right 4-Tab Action Cockpit */}
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row lg:overflow-hidden">
        {/* ZONE 2 (LEFT): Permanent Emotion Cycle Banner + 3 Focused Sub-Screens */}
        <section className="flex min-w-0 flex-1 flex-col overflow-hidden">
          {panoramic ? (
            <EmotionCycleBanner
              data={panoramic.emotion_header}
              selectedIso={tradeDate}
              onSelectDate={handleSelectDateFromCycle}
            />
          ) : (
            <div className="flex h-[152px] shrink-0 flex-col justify-between border-b border-hairline bg-panel p-3.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <SkeletonBlock className="h-5 w-24" />
                  <SkeletonBlock className="h-4 w-36" />
                </div>
                <span className="inline-flex items-center gap-1.5 text-[11px] text-ink2">
                  <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-optic" />
                  正在汇总情绪周期与近15日走势…
                </span>
              </div>
              <div className="grid grid-cols-4 gap-2">
                <SkeletonBlock className="h-11 w-full" />
                <SkeletonBlock className="h-11 w-full" />
                <SkeletonBlock className="h-11 w-full" />
                <SkeletonBlock className="h-11 w-full" />
              </div>
              <SkeletonBlock className="h-5 w-full" />
            </div>
          )}

          {/* 4 Focused Sub-Tab Switcher Bar */}
          <div className="flex shrink-0 items-center justify-between border-b border-hairline bg-rail px-3.5 text-xs">
            <div className="flex items-center gap-0.5 overflow-x-auto">
              <button
                type="button"
                onClick={() => setLeftTab("mainline")}
                className={`flex items-center gap-1.5 whitespace-nowrap border-b-2 px-2.5 py-2 font-semibold transition-colors ${
                  leftTab === "mainline"
                    ? "border-up text-up"
                    : "border-transparent text-ink2 hover:text-ink1"
                }`}
              >
                <Crown className="h-3.5 w-3.5" />
                主线与最高标
                {maxBoard > 0 && (
                  <span className="font-mono-num rounded bg-up/15 px-1 text-[9.5px] font-bold text-up">
                    {maxBoard}板
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={() => setLeftTab("flow")}
                className={`flex items-center gap-1.5 whitespace-nowrap border-b-2 px-2.5 py-2 font-semibold transition-colors ${
                  leftTab === "flow"
                    ? "border-gold text-gold"
                    : "border-transparent text-ink2 hover:text-ink1"
                }`}
              >
                <Network className="h-3.5 w-3.5" />
                一图看游资
                {panoramic && panoramic.flow_map.links.length > 0 && (
                  <span className="font-mono-num rounded bg-gold/15 px-1 text-[9.5px] font-bold text-gold">
                    {panoramic.flow_map.summary.high_conf_links}真
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={() => setLeftTab("lhb")}
                className={`flex items-center gap-1.5 whitespace-nowrap border-b-2 px-2.5 py-2 font-semibold transition-colors ${
                  leftTab === "lhb"
                    ? "border-optic text-optic"
                    : "border-transparent text-ink2 hover:text-ink1"
                }`}
              >
                <Users className="h-3.5 w-3.5" />
                龙虎榜验真
                {lhbStats && lhbStats.high_conf_traders_count > 0 && (
                  <span className="font-mono-num rounded bg-optic/15 px-1 text-[9.5px] font-bold text-optic">
                    {lhbStats.high_conf_traders_count}真/{lhbStats.active_traders_count}路
                  </span>
                )}
              </button>

              <button
                type="button"
                onClick={() => setLeftTab("noodle")}
                className={`flex items-center gap-1.5 whitespace-nowrap border-b-2 px-2.5 py-2 font-semibold transition-colors ${
                  leftTab === "noodle"
                    ? "border-down text-down"
                    : "border-transparent text-ink2 hover:text-ink1"
                }`}
              >
                <ShieldAlert className="h-3.5 w-3.5" />
                大面避雷
                {noodleStats && (noodleStats.broken_count > 0 || noodleStats.dt_count > 0) && (
                  <span className="font-mono-num rounded bg-down/15 px-1 text-[9.5px] font-bold text-down">
                    {noodleStats.broken_count}炸/{noodleStats.dt_count}跌
                  </span>
                )}
              </button>
            </div>

            <span className="font-mono-num hidden text-[10.5px] text-ink2 xl:inline">
              复盘日 {tradeDate} · 点票看图后可 ←/→ 连翻
            </span>
          </div>

          {/* Focused Sub-Panel Content */}
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            {!panoramic ? (
              <div className="flex-1 overflow-y-auto p-3.5">
                <PanelCardSkeleton cards={3} label="正在拆解多日主线趋势、空间龙成色与龙虎榜席位真伪" />
              </div>
            ) : leftTab === "mainline" ? (
              <MainlineHeightPanel
                mainlines={panoramic.mainline_and_height.mainlines}
                spaceDragons={panoramic.mainline_and_height.height_battle.space_dragons}
                yesterdayFeedback={panoramic.mainline_and_height.height_battle.yesterday_high_feedback}
                ladderGaps={panoramic.mainline_and_height.height_battle.ladder_gaps}
                gapAlert={panoramic.mainline_and_height.height_battle.gap_alert}
                relayDifficulty={panoramic.mainline_and_height.height_battle.relay_difficulty}
                relayVerdict={panoramic.mainline_and_height.height_battle.relay_verdict}
                sopPicks={sopPicks}
                onSelectStock={(sym, queueCtx?: QuickViewQueueContext) => selectStock(sym, true, queueCtx)}
                onAddToPlan={handleAddToPlan}
                onJumpTheme={jumpToThemeSector}
              />
            ) : leftTab === "flow" ? (
              <HotmoneyFlowMapPanel
                data={panoramic.flow_map}
                emotionHeader={panoramic.emotion_header}
                onSelectStock={(sym) =>
                  selectStock(sym, true, {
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
            ) : leftTab === "lhb" ? (
              <DragonTigerPanel
                data={panoramic.dragon_tiger}
                sopPicks={sopPicks}
                onSelectStock={(sym) =>
                  selectStock(sym, true, {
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
              <NoodleWarningPanel
                data={panoramic.noodle_warnings}
                onSelectStock={(sym) =>
                  selectStock(sym, true, {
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
        </section>

        {/* ZONE 3 (RIGHT): 5-Tab Action Cockpit (Resizable & Collapsible via Header Button or F key) */}
        {!reviewRightCollapsed && (
          <>
            <SplitResizer
              ariaLabel="拖拽调节复盘右侧操盘舱宽度，双击还原默认"
              onDragDelta={(dx) =>
                setReviewRightWidth(useTerminalStore.getState().reviewRightWidth - dx)
              }
              onReset={() => {
                resetPaneWidths("review");
                pushToast({ title: "右侧操盘舱宽度已还原默认", tone: "info" });
              }}
            />
            <aside
              style={{ "--pane-w": `${reviewRightWidth}px` } as CSSProperties}
              className="flex w-full shrink-0 flex-col border-t border-hairline bg-rail lg:w-[var(--pane-w)] lg:border-l lg:border-t-0"
            >
          <div className="grid grid-cols-5 border-b border-hairline bg-panel text-[11px]">
            <button
              type="button"
              onClick={() => setRightTab("plan")}
              className={`flex items-center justify-center gap-0.5 whitespace-nowrap py-2.5 font-semibold transition-colors ${
                rightTab === "plan"
                  ? "border-b-2 border-optic text-optic"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              <ClipboardList className="h-3 w-3 shrink-0" />
              明日计划
            </button>
            <button
              type="button"
              onClick={() => setRightTab("clip")}
              className={`flex items-center justify-center gap-0.5 whitespace-nowrap py-2.5 font-semibold transition-colors ${
                rightTab === "clip"
                  ? "border-b-2 border-purpleWarn text-purpleWarn"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              <ClipboardPaste className="h-3 w-3 shrink-0" />
              复盘剪藏
            </button>
            <button
              type="button"
              onClick={() => setRightTab("auction")}
              className={`flex items-center justify-center gap-0.5 whitespace-nowrap py-2.5 font-semibold transition-colors ${
                rightTab === "auction"
                  ? "border-b-2 border-gold text-gold"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              <Compass className="h-3 w-3 shrink-0" />
              竞价推演
            </button>
            <button
              type="button"
              onClick={() => setRightTab("slots")}
              className={`flex items-center justify-center gap-0.5 whitespace-nowrap py-2.5 font-semibold transition-colors ${
                rightTab === "slots"
                  ? "border-b-2 border-optic text-optic"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              <Radio className="h-3 w-3 shrink-0" />
              盯盘
              {activeSlotCount > 0 && (
                <span className="font-mono-num rounded bg-subtle px-1 text-[9px] text-gold">
                  {activeSlotCount}
                </span>
              )}
            </button>
            <button
              type="button"
              onClick={() => setRightTab("ledger")}
              className={`flex items-center justify-center gap-0.5 whitespace-nowrap py-2.5 font-semibold transition-colors ${
                rightTab === "ledger"
                  ? "border-b-2 border-up text-up"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              <Scale className="h-3 w-3 shrink-0" />
              账本
              {tradeLogs.length > 0 && (
                <span className="font-mono-num rounded bg-subtle px-1 text-[9px] text-ink1">
                  {tradeLogs.length}
                </span>
              )}
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-3.5">
            {rightTab === "plan" && (
              <SOPWizard tradeDate={tradeDate} playScript={panoramic?.play_script ?? null} />
            )}
            {rightTab === "clip" && (
              <ForumClipWorkspace tradeDate={tradeDate} onAddToPlan={handleAddToPlan} />
            )}
            {rightTab === "auction" && (
              <AuctionJudgePanel anchors={panoramic?.play_script.anchors ?? []} />
            )}
            {rightTab === "slots" && <PositionSlotTracker />}
            {rightTab === "ledger" && <TradeMirrorLedger />}
          </div>
          </aside>
          </>
        )}
      </div>
    </div>
  );
}
