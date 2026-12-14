"use client";

import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { option, setFilters } from "@/components/theme/discoveryRoute";
import { isLocalDay } from "@/lib/decisionSource";
import { useEffect, useState } from "react";
import {
  ArrowUpRight,
  Activity,
  BookOpen,
  ClipboardList,
  ClipboardPaste,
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
import { ReviewDestinations, ReviewExport } from "./ReviewActions";
import css from "./ReviewActions.module.css";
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

const SignalReview = dynamic(() => import("./SignalReview").then((m) => m.SignalReview));
type ReviewPrimaryTab = "overview" | "signals" | "hotmoney" | "ledger";
type HotmoneySubTab = "lhb" | "holdings";
type LedgerSubTab = "mirror" | "slots" | "clips";

export function DeductionWorkspace() {
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const slots = useTerminalStore((s) => s.slots);
  const tradeLogs = useTerminalStore((s) => s.tradeLogs);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const hidden = useTerminalStore((s) => s.privacyMode);
  const jumpToThemeSector = useTerminalStore((s) => s.jumpToThemeSector);
  const setMarketMoodStage = useTerminalStore((s) => s.setMarketMoodStage);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const params = useSearchParams();
  const overrideIso = params.get("day");
  const [savedTab, saveTab] = useSheetField<ReviewPrimaryTab>("review/active", "overview");
  const primaryTab = option<ReviewPrimaryTab>(
    params.get("tab"),
    ["signals", "hotmoney", "ledger", "overview"],
    savedTab
  );
  const setPrimaryTab = (tab: ReviewPrimaryTab) => {
    saveTab(tab);
    setFilters({ tab });
  };
  const [hotmoneySub, setHotmoneySub] = useSheetField<HotmoneySubTab>("review/lhb", "lhb");
  const [ledgerSub, setLedgerSub] = useSheetField<LedgerSubTab>("review/mirror", "mirror");

  const [loaded, setLoaded] = useState<HotmoneyReviewPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadSeq, setReloadSeq] = useState(0);

  const curDay = rollingDays[dayIdx] ?? rollingDays[rollingDays.length - 1];
  const storeDate = curDay?.iso ?? "";
  const badDate = overrideIso !== null && !isLocalDay(overrideIso);
  const tradeDate = badDate ? "" : overrideIso || storeDate;
  const panoramic = loaded?.trade_date === tradeDate ? loaded : null;
  const cutoff =
    tradeDate && (overrideIso !== null || tradeDate !== rollingDays.at(-1)?.iso) ? tradeDate : undefined;
  const { element: overview } = useScrollPlace("review/overview/" + tradeDate + "/" + primaryTab);
  const preview = (symbol: string, ctx?: QuickViewQueueContext) =>
    openQuickView(symbol, {
      day: cutoff,
      title: ctx?.title ?? "市场复盘",
      items: ctx?.items ?? [],
    });

  const signals = primaryTab === "signals";
  useEffect(() => {
    if (signals) {
      setLoading(false);
      return;
    }
    if (!tradeDate) {
      setLoading(false);
      setLoadError("暂无可核对的交易日，请稍后重试");
      return;
    }
    let alive = true;
    setLoading(true);
    setLoadError(null);
    api
      .hotmoneyReview(tradeDate)
      .then((res) => {
        if (!alive) return;
        if (res.trade_date !== tradeDate) {
          setLoadError("未取得所选日期的复盘资料");
          return;
        }
        setLoaded(res);
        setLoadError(null);
        if (!cutoff) setMarketMoodStage(res.emotion_header.stage_key);
      })
      .catch(() => {
        if (!alive) return;
        setLoadError("复盘数据暂时无法读取，请稍后重试");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [tradeDate, reloadSeq, setMarketMoodStage, signals, cutoff]);

  const handleSelectDateFromCycle = (iso: string) => {
    const idx = rollingDays.findIndex((d) => d.iso === iso);
    if (idx >= 0) {
      setFilters({ day: null });
      setDayIdx(idx);
    } else {
      setFilters({ day: iso });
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
      if (useAuthStore.getState().accessToken !== accessToken) return;
      if (!pool.some((x) => x.symbol === clean)) throw Error();
      setResearchPool(pool);
      if (sopPicks.includes(clean)) {
        pushToast({ title: `${name} 已在明日计划与作战池中`, tone: "info" });
        return;
      }
      if (!(await persistSopPicks(accessToken, [clean]))) {
        pushToast({ title: "观察池已更新，明日观察未能保存，请重试", tone: "warn" });
        return;
      }
      pushToast({
        title: `已加入「明日计划」与作战池：${name}`,
        description: "可在页面底部「明日操盘剧本与个人计划」中编辑保存",
        tone: "success",
      });
    } catch {
      if (useAuthStore.getState().accessToken !== accessToken) return;
      pushToast({
        title: "未能确认明日观察，请刷新核对",
        tone: "danger",
      });
    }
  };

  const activeSlotCount = hidden ? 0 : slots.filter((s) => Boolean(s.symbol)).length;
  const maxBoard =
    panoramic?.emotion_header.pulse_metrics.max_board ?? (tradeDate === storeDate ? curDay?.ceil : 0) ?? 0;
  const lhbCount = panoramic?.dragon_tiger.summary_stats.total_stocks ?? 0;
  const ledgerBadge = hidden ? 0 : activeSlotCount + tradeLogs.length;

  const topTabs: UnderlineTabItem<ReviewPrimaryTab>[] = [
    {
      key: "overview",
      label: "复盘总览",
      icon: <ClipboardList className="h-3.5 w-3.5" />,
      badge: maxBoard > 0 ? `${maxBoard}板` : null,
      tone: "up",
    },
    {
      key: "signals",
      label: "信号复盘",
      icon: <Activity className="h-3.5 w-3.5" />,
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
    <div className="pgc-workspace-frame flex min-h-full min-h-0 w-full flex-col bg-app lg:h-full lg:overflow-hidden">
      {/* Clean Single Top Navigation Bar */}
      <UnderlineTabs
        ariaLabel="盘后复盘主视图"
        items={topTabs}
        activeKey={primaryTab}
        onChange={setPrimaryTab}
        className={css.toolbar}
        rightSlot={
          <div className={css.tools}>
            <ReviewDestinations day={tradeDate} />
            {overrideIso !== null ? (
              <button className="desk-button !text-gold" onClick={() => setFilters({ day: null })}>
                {badDate ? "日期无效" : overrideIso} · 返回日历
              </button>
            ) : (
              <TradingCalendarPicker align="right" />
            )}
            {loading && (
              <span aria-live="polite" className="sr-only">
                正在更新 {tradeDate}
              </span>
            )}
            {primaryTab !== "signals" && panoramic && (
              <ReviewExport key={tradeDate} data={panoramic} current={!cutoff} />
            )}
          </div>
        }
      />

      {primaryTab === "signals" && <SignalReview day={tradeDate} selectDay={handleSelectDateFromCycle} />}
      {primaryTab === "overview" && (
        <div data-preview-day={cutoff} ref={overview} className="min-h-0 flex-1 overflow-y-auto">
          {!panoramic ? (
            <div className="mx-auto max-w-2xl p-6">
              {loadError ? (
                <div className="rounded-[var(--desk-round)] border border-statusDanger/35 bg-statusDanger/10 p-5 text-center text-xs text-statusDanger">
                  <div className="font-semibold">{loadError}</div>
                  <button
                    type="button"
                    onClick={() => setReloadSeq((n) => n + 1)}
                    className="mt-3 rounded-[5px] border border-statusDanger/50 px-3 py-1 font-semibold hover:bg-statusDanger hover:text-white"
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
              onSelectStock={preview}
              onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
              onJumpTheme={jumpToThemeSector}
            />
          )}
        </div>
      )}

      {/* Tab 2: Clean Hot-Money & Dragon-Tiger Board (2 views only, hairball flow removed) */}
      {primaryTab === "hotmoney" && (
        <div
          data-preview-day={hotmoneySub === "lhb" ? cutoff : undefined}
          className="flex min-h-0 flex-1 flex-col overflow-hidden"
        >
          <div className={css.subBar}>
            <div className={css.subTabs}>
              <button
                type="button"
                onClick={() => setHotmoneySub("lhb")}
                className={`inline-flex items-center gap-1.5 rounded-[5px] px-3 py-1 font-semibold transition-colors ${
                  hotmoneySub === "lhb" ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <Users className="h-3.5 w-3.5" />
                当日龙虎榜
              </button>
              <button
                type="button"
                onClick={() => setHotmoneySub("holdings")}
                className={`inline-flex items-center gap-1.5 rounded-[5px] px-3 py-1 font-semibold transition-colors ${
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
              onSelectStock={preview}
              onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
            />
          ) : loadError ? (
            <button className="desk-button" onClick={() => setReloadSeq((v) => v + 1)}>
              {loadError}
            </button>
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
          <div className={css.subBar}>
            <div className={css.subTabs}>
              <button
                type="button"
                onClick={() => setLedgerSub("mirror")}
                className={`inline-flex items-center gap-1.5 rounded-[5px] px-3 py-1 font-semibold transition-colors ${
                  ledgerSub === "mirror" ? "bg-panel text-up shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <Scale className="h-3.5 w-3.5" />
                行为复盘
              </button>
              <button
                type="button"
                onClick={() => setLedgerSub("slots")}
                className={`inline-flex items-center gap-1.5 rounded-[5px] px-3 py-1 font-semibold transition-colors ${
                  ledgerSub === "slots" ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <Radio className="h-3.5 w-3.5" />
                核心计划{!hidden && " (" + activeSlotCount + ")"}
              </button>
              <button
                type="button"
                onClick={() => setLedgerSub("clips")}
                className={`inline-flex items-center gap-1.5 rounded-[5px] px-3 py-1 font-semibold transition-colors ${
                  ledgerSub === "clips" ? "bg-panel text-purpleWarn shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                <ClipboardPaste className="h-3.5 w-3.5" />
                复盘剪藏
              </button>
            </div>
            <Link href="/trade" className="desk-button">
              交易账本
              <ArrowUpRight size={13} />
            </Link>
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
