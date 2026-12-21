"use client";

import { WorkspaceBar } from "@/components/shared/WorkspaceBar";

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
  ArrowLeft,
  TrendingUp,
} from "lucide-react";
import { PanelCardSkeleton } from "@/components/shared/SkeletonLoader";
import { TradingCalendarPicker } from "@/components/shared/TradingCalendarPicker";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { blockedSymbols, reviewHidden } from "./reviewGuards";
import { ReviewDestinations, ReviewExport } from "./ReviewActions";
import css from "./ReviewActions.module.css";
import { persistSopPicks } from "@/lib/sopSync";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { cycleQuery } from "@/lib/workspaceQueries";
import { FetchingBar } from "@/components/shared/FetchingBar";
import { SeatLeaderboardPanel } from "./SeatLeaderboardPanel";
import { HotmoneyWorkbar, hotmoneyViews, type HotmoneyNav } from "./HotmoneyWorkbar";
import { DragonTigerPanel } from "./DragonTigerPanel";
import { ForumClipWorkspace } from "./ForumClipWorkspace";
import { HotmoneyHoldingsPanel } from "./HotmoneyHoldingsPanel";
import { PositionSlotTracker } from "./PositionSlotTracker";
import { ReviewOverviewFlow } from "./ReviewOverviewFlow";
import { TradeMirrorLedger } from "./TradeMirrorLedger";

const SignalReview = dynamic(() => import("./SignalReview").then((m) => m.SignalReview));
const primaryTabs = ["overview", "signals", "hotmoney"] as const;
type ReviewPrimaryTab = (typeof primaryTabs)[number];
type LedgerSubTab = "mirror" | "slots";

export function DeductionWorkspace() {
  const hidden = useTerminalStore(reviewHidden);
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const jumpToThemeSector = useTerminalStore((s) => s.jumpToThemeSector);
  const setMarketMoodStage = useTerminalStore((s) => s.setMarketMoodStage);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const params = useSearchParams();
  const overrideIso = params.get("day");
  const [savedTab, saveTab] = useSheetField<ReviewPrimaryTab>("review/active", "overview");
  const tab = params.get("tab");
  const specialist = tab === "clips" || tab === "ledger";
  const primaryTab = option(tab, primaryTabs, option(savedTab, primaryTabs, "overview"));
  const hotmoneySub = option(params.get("sub"), hotmoneyViews, "lhb");
  const setHotmoneySub = (sub: HotmoneyNav["hotmoneySub"]) => setFilters({ tab: "hotmoney", sub });
  const setPrimaryTab = (tab: ReviewPrimaryTab) => {
    saveTab(tab);
    setFilters({ tab, sub: tab === "hotmoney" ? hotmoneySub : null });
  };

  const curDay = rollingDays[dayIdx] ?? rollingDays[rollingDays.length - 1];
  const storeDate = curDay?.iso ?? "";
  const badDate = overrideIso !== null && !isLocalDay(overrideIso);
  const tradeDate = badDate ? "" : overrideIso || storeDate;
  const cutoff =
    tradeDate && (overrideIso !== null || params.get("cutoff") === "1" || tradeDate !== rollingDays.at(-1)?.iso)
      ? tradeDate
      : undefined;
  const { element: overview } = useScrollPlace(specialist ? "" : "review/overview/" + tradeDate + "/" + primaryTab);
  const preview = (symbol: string, ctx?: QuickViewQueueContext) =>
    openQuickView(symbol, {
      day: ctx?.day ?? cutoff,
      title: ctx?.title ?? "市场复盘",
      items: ctx?.items ?? [],
    });

  const needsReview = !specialist && primaryTab !== "signals";
  // Share the dated report with the market cycle and agent evidence panels.
  const review = useQuery({
    ...cycleQuery(tradeDate),
    enabled: needsReview && !!tradeDate,
    placeholderData: keepPreviousData,
  });
  const changing = needsReview && !!tradeDate && review.isPlaceholderData;
  const panoramic = changing || review.data?.trade_date === tradeDate ? review.data : null;
  const loading = review.isFetching;
  const loadError = !tradeDate ? "暂无可核对的交易日，请稍后重试"
    : review.isError ? "复盘数据暂时无法读取，请稍后重试"
    : review.data && !panoramic ? "未取得所选日期的复盘资料" : null;
  useEffect(() => {
    if (needsReview && !changing && !cutoff && panoramic) setMarketMoodStage(panoramic.emotion_header.stage_key);
  }, [panoramic, setMarketMoodStage, needsReview, cutoff, changing]);

  const handleSelectDateFromCycle = (iso: string) => {
    const idx = rollingDays.findIndex((d) => d.iso === iso);
    if (idx >= 0) {
      setFilters({ day: null, cutoff: null });
      setDayIdx(idx);
    } else {
      setFilters({ day: iso });
    }
  };

  const blocked = blockedSymbols(panoramic);
  const handleAddToPlan = async (sym: string, name: string) => {
    if (changing || hidden || reviewHidden() || blocked.has(sym.toUpperCase())) return;
    const clean = sym.toUpperCase();
    if (!accessToken) {
      openGuestAuthGate("登录后可将复盘标的加入明日计划与待买预案并云端同步");
      return;
    }
    try {
      const pool = await api.addResearchPool(accessToken, [clean], "盘后复盘加入");
      if (reviewHidden() || useAuthStore.getState().accessToken !== accessToken) return;
      if (!pool.some((x) => x.symbol === clean)) throw Error();
      setResearchPool(pool);
      if (sopPicks.includes(clean)) {
        pushToast({ title: `${name} 已在明日计划与待买预案中`, tone: "info" });
        return;
      }
      if (reviewHidden()) return;
      const saved = await persistSopPicks(accessToken, [clean]);
      if (reviewHidden() || useAuthStore.getState().accessToken !== accessToken) return;
      if (!saved) {
        pushToast({ title: "待买预案已更新，明日观察未能保存，请重试", tone: "warn" });
        return;
      }
      pushToast({
        title: `已加入「明日计划」与待买预案：${name}`,
        description: "可在复盘简报的「次日计划」中编辑保存",
        tone: "success",
      });
    } catch {
      if (reviewHidden() || useAuthStore.getState().accessToken !== accessToken) return;
      pushToast({
        title: "未能确认明日观察，请刷新核对",
        tone: "danger",
      });
    }
  };

  const maxBoard =
    panoramic?.emotion_header.pulse_metrics.max_board ?? (tradeDate === storeDate ? curDay?.ceil : 0) ?? 0;
  const lhbCount = panoramic?.dragon_tiger.summary_stats.total_stocks ?? 0;

  const topTabs: UnderlineTabItem<ReviewPrimaryTab>[] = [
    {
      key: "overview",
      label: "复盘简报",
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
  ];

  const cover = <p className="p-4 text-sm text-ink2">已开启隐私保护，复盘内容已隐藏。</p>;
  if (specialist) {
    return (
      <div className="pgc-workspace-frame flex min-h-0 w-full flex-col lg:h-full">
        <WorkspaceBar
          className="text-xs"
          left={<>
            <button className="desk-button !text-optic" onClick={() => setPrimaryTab("overview")}>
              <ArrowLeft size={14} />返回复盘简报
            </button>
            <h2 className="truncate border-l border-hairline pl-3 font-semibold">
              {tab === "clips" ? <>观点剪藏<span className="hidden sm:inline"> · 外部复盘拆解与作者追踪</span></> : "旧版入口"}
            </h2>
          </>}
          right={<Link href="/trade" className="desk-button">我的交易账本 <ArrowUpRight size={13} /></Link>}
        />
        <div className="min-h-0 flex-1 overflow-y-auto">
          {hidden ? cover : tab === "clips" ? (
            <ForumClipWorkspace tradeDate={tradeDate} onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)} />
          ) : <LedgerHandoff />}
        </div>
      </div>
    );
  }

  return (
    <div className="pgc-workspace-frame relative flex min-h-full min-h-0 w-full flex-col bg-app lg:h-full lg:overflow-hidden">
      <FetchingBar active={needsReview && loading} />
      <UnderlineTabs
        ariaLabel="盘后复盘主视图"
        items={topTabs}
        activeKey={primaryTab}
        onChange={setPrimaryTab}
        className={"pgc-workspace-bar " + css.toolbar}
        rightSlot={
          <div className={css.tools}>
            <ReviewDestinations day={tradeDate} />
            {overrideIso !== null || params.get("cutoff") === "1" ? (
              <button className="desk-button !text-gold" onClick={() => setFilters({ day: null, cutoff: null })}>
                {badDate ? "日期无效" : tradeDate} · 返回日历
              </button>
            ) : (
              <TradingCalendarPicker align="right" />
            )}
            {loading && (
              <span aria-live="polite" className="sr-only">
                正在更新 {tradeDate}
              </span>
            )}
            {!hidden && primaryTab !== "signals" && !changing && panoramic && (
              <ReviewExport key={tradeDate} data={panoramic} current={!cutoff} />
            )}
          </div>
        }
      />

      {hidden && primaryTab !== "overview" && cover}
      {!hidden && primaryTab === "signals" && (
        <SignalReview
          day={tradeDate}
          selectDay={handleSelectDateFromCycle}
          historical={Boolean(cutoff)}
          onSelectStock={preview}
          onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
        />
      )}
      {primaryTab === "overview" && (
        <div inert={changing} data-preview-day={cutoff} ref={overview} className="min-h-0 flex-1 overflow-y-auto">
          {!panoramic ? (
            <div className="mx-auto max-w-2xl p-4">
              {loadError ? (
                <div className="rounded-card border border-statusDanger/35 bg-statusDanger/10 p-4 text-center text-xs text-statusDanger">
                  <div className="font-semibold">{loadError}</div>
                  <button
                    type="button"
                    onClick={() => tradeDate && void review.refetch()}
                    className="mt-3 rounded-subtle border border-statusDanger/50 px-3 py-1 font-semibold hover:bg-statusDanger hover:text-white"
                  >
                    重新加载
                  </button>
                </div>
              ) : (
                <PanelCardSkeleton cards={3} label="正在汇总当日复盘…" />
              )}
            </div>
          ) : (
            <ReviewOverviewFlow
              tradeDate={panoramic.trade_date}
              panoramic={panoramic}
              historical={changing || Boolean(cutoff)}
              sopPicks={sopPicks}
              onSelectDate={handleSelectDateFromCycle}
              onSelectStock={preview}
              onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
              onJumpTheme={jumpToThemeSector}
            />
          )}
        </div>
      )}

      {!hidden && primaryTab === "hotmoney" && (
        <div
          inert={changing && hotmoneySub === "lhb"}
          data-hotmoney-desk=""
          data-preview-day={hotmoneySub === "lhb" ? cutoff : undefined}
          className="flex min-h-0 flex-1 flex-col overflow-hidden"
        >
          {hotmoneySub === "lhb" && !panoramic && (
            <HotmoneyWorkbar hotmoneySub={hotmoneySub} onChangeSub={setHotmoneySub} />
          )}
          {hotmoneySub === "seats" ? (
            <>
              <HotmoneyWorkbar hotmoneySub={hotmoneySub} onChangeSub={setHotmoneySub} />
              {cutoff && (
                <p className="bg-rail px-3 py-1 text-xs text-ink1">
                  席位榜与档案按最近交易日统计，不随回看日期变动。
                </p>
              )}
              <SeatLeaderboardPanel onInspectStock={preview} onSelectStock={openFullWatch} />
            </>
          ) : hotmoneySub === "holdings" ? (
            <HotmoneyHoldingsPanel
              hotmoneySub={hotmoneySub} onChangeSub={setHotmoneySub}
              sopPicks={sopPicks}
              onSelectStock={(sym, queueCtx) => openQuickView(sym, queueCtx)}
              onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
            />
          ) : panoramic ? (
            <DragonTigerPanel
              key={panoramic.trade_date} hotmoneySub={hotmoneySub} onChangeSub={setHotmoneySub}
              historical={!!cutoff || panoramic.dragon_tiger.data_date !== tradeDate}
              data={panoramic.dragon_tiger}
              sopPicks={sopPicks}
              onSelectStock={preview}
              onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
            />
          ) : loadError ? (
            <button className="desk-button" onClick={() => tradeDate && void review.refetch()}>
              {loadError}
            </button>
          ) : (
            <div className="p-4">
              <PanelCardSkeleton cards={2} label="正在加载当日龙虎榜明细..." />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function LedgerHandoff() {
  const [stored, switchTo] = useSheetField<LedgerSubTab>("review/mirror", "mirror");
  const slots = stored === "slots";
  const [expanded, setExpanded] = useState(false);
  return (
    <section className="mx-auto max-w-[1160px] space-y-4 p-4">
      <h2 className="text-base font-semibold">「账本与剪藏」已拆分为两个独立入口</h2>
      <div className="grid gap-3 md:grid-cols-2">
        {[
          { href: "/trade", title: "前往我的交易账本", Icon: BookOpen,
            hint: "记录实盘或模拟成交，管理执行计划，核对错题与每日复盘日记。" },
          { href: "/review?tab=clips", title: "打开观点剪藏", Icon: ClipboardPaste,
            hint: "粘贴外部复盘文字或截图，拆解核心标的并跟踪作者历史兑现率。" },
        ].map(({ href, title, hint, Icon }) => (
          <Link key={href} href={href} className="panel-card p-4 hover:border-optic/50 active:bg-subtle">
            <span className="flex items-center gap-2 text-sm font-semibold text-optic">
              <Icon size={17} />{title}<ArrowUpRight className="ml-auto" size={15} />
            </span>
            <p className="mt-3 text-xs leading-5 text-ink2">{hint}</p>
          </Link>
        ))}
      </div>
      <details className="border-t border-hairline text-xs" onToggle={(e) => setExpanded(e.currentTarget.open)}>
        <summary className="cursor-pointer py-3 text-ink2 hover:text-ink1">查看旧版五格计划与行为记录（兼容入口）</summary>
        <div className={css.subBar}>
          <div className={css.subTabs}>
            <button className="desk-button" aria-pressed={slots} onClick={() => switchTo("slots")}>核心计划</button>
            <button className="desk-button" aria-pressed={!slots} onClick={() => switchTo("mirror")}>行为复盘</button>
          </div>
        </div>
        {expanded && (slots ? <PositionSlotTracker /> : <TradeMirrorLedger />)}
      </details>
    </section>
  );
}
