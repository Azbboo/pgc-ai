"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ArrowUpRight,
  BookOpen,
  ClipboardList,
  ClipboardPaste,
  ImageDown,
  LockKeyhole,
  Radio,
  Scale,
  TrendingUp,
  Users,
} from "lucide-react";
import { PanelCardSkeleton } from "@/components/shared/SkeletonLoader";
import { TradingCalendarPicker } from "@/components/shared/TradingCalendarPicker";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { exportDailyReviewPoster } from "@/lib/reviewPosterExport";
import { persistSopPicks } from "@/lib/sopSync";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload } from "@/types/terminal";
import { DragonTigerPanel } from "./DragonTigerPanel";
import { ForumClipWorkspace } from "./ForumClipWorkspace";
import { HotmoneyHoldingsPanel } from "./HotmoneyHoldingsPanel";
import { PositionSlotTracker } from "./PositionSlotTracker";
import { ReviewOverviewFlow } from "./ReviewOverviewFlow";
import { TradeMirrorLedger } from "./TradeMirrorLedger";

type ReviewPrimaryTab = "overview" | "hotmoney" | "ledger";
type HotmoneySubTab = "lhb" | "holdings";
type LedgerSubTab = "mirror" | "slots" | "clips";

/**
 * Clean, Low-Noise Post-Market Review Workspace (`/review`):
 * - Only 3 clean primary tabs: 「复盘总览」 | 「游资龙虎榜」 | 「账本与剪藏」
 * - No nested /atlas, no hairball flow graph, no duplicate 3rd LHB, no hidden 5-tab right drawer
 * - Tomorrow playbook & personal plan live directly at the bottom of the main review flow
 */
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
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const [primaryTab, setPrimaryTab] = useState<ReviewPrimaryTab>("overview");
  const [hotmoneySub, setHotmoneySub] = useState<HotmoneySubTab>("lhb");
  const [ledgerSub, setLedgerSub] = useState<LedgerSubTab>("mirror");

  const [overrideIso, setOverrideIso] = useState<string | null>(null);
  const [panoramic, setPanoramic] = useState<HotmoneyReviewPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadSeq, setReloadSeq] = useState(0);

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
        description: "可在页面底部「明日操盘剧本与个人计划」中编辑保存",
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

  const activeSlotCount = slots.filter((s) => Boolean(s.symbol)).length;
  const maxBoard = panoramic?.emotion_header.pulse_metrics.max_board ?? curDay?.ceil ?? 0;
  const lhbCount = panoramic?.dragon_tiger.summary_stats.total_stocks ?? 0;
  const ledgerBadge = activeSlotCount + tradeLogs.length;

  const topTabs: UnderlineTabItem<ReviewPrimaryTab>[] = [
    {
      key: "overview",
      label: "复盘总览",
      icon: <ClipboardList className="h-3.5 w-3.5" />,
      badge: maxBoard > 0 ? `${maxBoard}板` : null,
      tone: "up",
    },
    {
      key: "hotmoney",
      label: "游资龙虎榜",
      icon: <TrendingUp className="h-3.5 w-3.5" />,
      badge: lhbCount > 0 ? `${lhbCount}股` : null,
      tone: "gold",
    },
    {
      key: "ledger",
      label: "账本与剪藏",
      icon: <BookOpen className="h-3.5 w-3.5" />,
      badge: ledgerBadge > 0 ? ledgerBadge : null,
      tone: "optic",
    },
  ];

  return (
    <div className="flex min-h-full min-h-0 w-full flex-col bg-app lg:h-full lg:overflow-hidden">
      {/* Clean Single Top Navigation Bar */}
      <UnderlineTabs
        ariaLabel="盘后复盘主视图"
        items={topTabs}
        activeKey={primaryTab}
        onChange={setPrimaryTab}
        className="shrink-0 bg-panel px-4"
        rightSlot={
          <div className="flex flex-wrap items-center gap-2 py-1.5">
            <TradingCalendarPicker align="right" />

            {loading && (
              <span className="hidden text-[11px] text-optic xl:inline">更新 {tradeDate} 中...</span>
            )}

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
                    title: "已导出《盘后复盘战报》高清图",
                    description: `PGC游资复盘战报_${panoramic.trade_date}.png`,
                    tone: "success",
                  });
                }}
                title="导出今日盘后复盘战报图片"
                aria-label="导出复盘战报"
                className="inline-flex items-center gap-1 rounded-lg border border-gold/45 bg-gold/12 px-2.5 py-1 text-[11px] font-semibold text-gold transition-colors hover:bg-gold hover:text-slate-950"
              >
                <ImageDown className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">导出战报</span>
              </button>
            )}

            {!authUser && (
              <button
                type="button"
                onClick={() => openGuestAuthGate("登录后可云端保存明日计划与交易账本")}
                className="inline-flex items-center gap-1 rounded-lg border border-optic/50 bg-optic/10 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic/20"
              >
                <LockKeyhole className="h-3 w-3" />
                登录
              </button>
            )}
          </div>
        }
      />

      {/* Tab 1: Breathable 4-Step Post-Market Review Flow */}
      {primaryTab === "overview" && (
        <div className="min-h-0 flex-1 overflow-y-auto">
          {!panoramic ? (
            <div className="mx-auto max-w-2xl p-6">
              {loadError ? (
                <div className="rounded-xl border border-statusDanger/35 bg-statusDanger/10 p-5 text-center text-xs text-statusDanger">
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
                <PanelCardSkeleton cards={3} label="正在汇总大盘情绪、核心主线与明日计划..." />
              )}
            </div>
          ) : (
            <ReviewOverviewFlow
              tradeDate={tradeDate}
              panoramic={panoramic}
              sopPicks={sopPicks}
              onSelectDate={handleSelectDateFromCycle}
              onSelectStock={(sym, queueCtx?: QuickViewQueueContext) => openQuickView(sym, queueCtx)}
              onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
              onJumpTheme={jumpToThemeSector}
            />
          )}
        </div>
      )}

      {/* Tab 2: Clean Hot-Money & Dragon-Tiger Board (2 views only, hairball flow removed) */}
      {primaryTab === "hotmoney" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel/60 px-4 py-2 text-xs">
            <div className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-subtle p-0.5 text-[11.5px]">
              <button
                type="button"
                onClick={() => setHotmoneySub("lhb")}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 font-semibold transition-colors ${
                  hotmoneySub === "lhb" ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <Users className="h-3.5 w-3.5" />
                当日龙虎榜
              </button>
              <button
                type="button"
                onClick={() => setHotmoneySub("holdings")}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 font-semibold transition-colors ${
                  hotmoneySub === "holdings" ? "bg-panel text-gold shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <TrendingUp className="h-3.5 w-3.5" />
                游资持仓榜
              </button>
            </div>

            <Link
              href="/agent?mode=kol"
              className="inline-flex items-center gap-1 text-xs font-semibold text-optic hover:underline"
            >
              查看游资与博主胜率榜
              <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          {hotmoneySub === "holdings" ? (
            <HotmoneyHoldingsPanel
              sopPicks={sopPicks}
              onSelectStock={(sym, queueCtx) => openQuickView(sym, queueCtx)}
              onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
            />
          ) : panoramic ? (
            <DragonTigerPanel
              data={panoramic.dragon_tiger}
              sopPicks={sopPicks}
              onSelectStock={(sym) => openQuickView(sym)}
              onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
            />
          ) : (
            <div className="p-6">
              <PanelCardSkeleton cards={2} label="正在加载当日龙虎榜明细..." />
            </div>
          )}
        </div>
      )}

      {/* Tab 3: Personal Trade Ledger, Watch Slots & Review Clips */}
      {primaryTab === "ledger" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel/60 px-4 py-2 text-xs">
            <div className="inline-flex items-center gap-1 rounded-lg border border-hairline bg-subtle p-0.5 text-[11.5px]">
              <button
                type="button"
                onClick={() => setLedgerSub("mirror")}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 font-semibold transition-colors ${
                  ledgerSub === "mirror" ? "bg-panel text-up shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <Scale className="h-3.5 w-3.5" />
                交割账本
              </button>
              <button
                type="button"
                onClick={() => setLedgerSub("slots")}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 font-semibold transition-colors ${
                  ledgerSub === "slots" ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <Radio className="h-3.5 w-3.5" />
                持仓计划槽 ({activeSlotCount})
              </button>
              <button
                type="button"
                onClick={() => setLedgerSub("clips")}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1 font-semibold transition-colors ${
                  ledgerSub === "clips" ? "bg-panel text-purpleWarn shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <ClipboardPaste className="h-3.5 w-3.5" />
                复盘剪藏与博主
              </button>
            </div>
            <span className="text-[11px] text-ink2">记录每笔实盘交割与外部复盘摘录，形成个人交易闭环</span>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto">
            <div className="mx-auto max-w-[1160px] p-4 md:p-5">
              {ledgerSub === "mirror" && <TradeMirrorLedger />}
              {ledgerSub === "slots" && <PositionSlotTracker />}
              {ledgerSub === "clips" && (
                <ForumClipWorkspace
                  tradeDate={tradeDate}
                  onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
                />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
