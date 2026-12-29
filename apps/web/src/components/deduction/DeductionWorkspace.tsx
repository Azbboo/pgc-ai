"use client";

import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { option, setFilters } from "@/components/theme/discoveryRoute";
import { isLocalDay } from "@/lib/decisionSource";
import { isReadOnlySession } from "@/lib/authSession";
import { legacyReviewRedirectUrl } from "@/lib/legacyRoute";
import { useEffect, useRef } from "react";
import { Activity, ClipboardList, TrendingUp } from "lucide-react";
import { PanelCardSkeleton } from "@/components/shared/SkeletonLoader";
import { TradingCalendarPicker } from "@/components/shared/TradingCalendarPicker";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { validTicker } from "@/lib/routes";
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
import { HotmoneyWorkbar, type HotmoneyNav } from "./HotmoneyWorkbar";
import { DragonTigerPanel } from "./DragonTigerPanel";
import { HotmoneyHoldingsPanel } from "./HotmoneyHoldingsPanel";
import { ReviewOverviewFlow } from "./ReviewOverviewFlow";
import { normalizeCampParam, normalizeFlagParam, normalizeHotmoneySub } from "./lhbHelpers";

const SignalReview = dynamic(() => import("./SignalReview").then((m) => m.SignalReview));
const primaryTabs = ["overview", "signals", "hotmoney"] as const;
type ReviewPrimaryTab = (typeof primaryTabs)[number];

export function DeductionWorkspace() {
  const hidden = useTerminalStore(reviewHidden);
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const jumpToThemeSector = useTerminalStore((s) => s.jumpToThemeSector);
  const setMarketMoodStage = useTerminalStore((s) => s.setMarketMoodStage);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const router = useRouter();
  const params = useSearchParams();
  const rawDay = params.get("day");
  const rawDate = params.get("date");
  const overrideIso = rawDay ?? rawDate;
  const [savedTab, saveTab] = useSheetField<ReviewPrimaryTab>("review/active", "overview");
  const tab = params.get("tab");
  const legacyRedirect = legacyReviewRedirectUrl(params);
  useEffect(() => {
    if (legacyRedirect) router.replace(legacyRedirect, { scroll: false });
  }, [legacyRedirect, router]);

  // Normalize legacy ?date=YYYY-MM-DD into canonical ?day=YYYY-MM-DD so TerminalShell/marketDate enter historical mode.
  useEffect(() => {
    if (rawDay === null && rawDate && isLocalDay(rawDate)) {
      setFilters({ day: rawDate, date: null });
    }
  }, [rawDay, rawDate]);

  const primaryTab = option(tab, primaryTabs, option(savedTab, primaryTabs, "overview"));
  const hotmoneySub = normalizeHotmoneySub(params.get("sub"));
  const urlCamp = normalizeCampParam(params.get("camp"));
  const urlFlag = normalizeFlagParam(params.get("flag"));
  const urlSymbol = (params.get("symbol") ?? "").trim().toUpperCase() || null;

  const lastDeductionRef = useRef<string | null>(null);
  useEffect(() => {
    if (tab !== "deduction" || !urlSymbol || hidden || !validTicker(urlSymbol, "CN_A")) return;
    if (lastDeductionRef.current === urlSymbol) return;
    lastDeductionRef.current = urlSymbol;
    openQuickView(urlSymbol, { title: "热议标的复盘推演", items: [] });
  }, [tab, urlSymbol, hidden, openQuickView]);

  const setHotmoneySub = (sub: HotmoneyNav["hotmoneySub"]) => {
    const clearDeep =
      sub !== "lhb" && (params.has("camp") || params.has("flag") || params.has("symbol"))
        ? { camp: null, flag: null, symbol: null }
        : {};
    setFilters({ tab: "hotmoney", sub, ...clearDeep });
  };

  const setPrimaryTab = (nextTab: ReviewPrimaryTab) => {
    saveTab(nextTab);
    const clearDeep =
      nextTab !== "hotmoney" && (params.has("camp") || params.has("flag") || params.has("symbol"))
        ? { camp: null, flag: null, symbol: null }
        : {};
    setFilters({ tab: nextTab, sub: nextTab === "hotmoney" ? hotmoneySub : null, ...clearDeep });
  };

  const curDay = rollingDays[dayIdx] ?? rollingDays[rollingDays.length - 1];
  const storeDate = curDay?.iso ?? "";
  const badDate = overrideIso !== null && !isLocalDay(overrideIso);
  const tradeDate = badDate ? "" : overrideIso || storeDate;
  const cutoff =
    tradeDate && (overrideIso !== null || params.get("cutoff") === "1" || tradeDate !== rollingDays.at(-1)?.iso)
      ? tradeDate
      : undefined;

  const { element: overview } = useScrollPlace(legacyRedirect ? "" : "review/overview/" + tradeDate + "/" + primaryTab);
  const preview = (symbol: string, ctx?: QuickViewQueueContext) =>
    openQuickView(symbol, {
      day: ctx?.day ?? cutoff,
      title: ctx?.title ?? "市场复盘",
      items: ctx?.items ?? [],
    });

  const needsReview = !legacyRedirect && primaryTab !== "signals";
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
    const clearDeep = { camp: null, flag: null, symbol: null };
    if (idx >= 0) {
      setFilters({ day: null, date: null, cutoff: null, ...clearDeep });
      setDayIdx(idx);
    } else {
      setFilters({ day: iso, date: null, ...clearDeep });
    }
  };

  const blocked = blockedSymbols(panoramic);
  const isAdmin = authUser?.role === "admin";
  const handleAddToPlan = async (sym: string, name: string) => {
    if (changing || hidden || reviewHidden() || panoramic?.trade_date !== tradeDate || blocked.has(sym.toUpperCase())) return;
    const clean = sym.toUpperCase();
    if (isReadOnlySession(authUser, accessToken) || !accessToken) {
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
  const lhbCount =
    panoramic?.dragon_tiger.listed_stocks?.length ?? panoramic?.dragon_tiger.summary_stats?.total_stocks ?? 0;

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

  const handleManualCalendarSelect = () => {
    if (params.has("camp") || params.has("flag") || params.has("symbol")) {
      setFilters({ camp: null, flag: null, symbol: null });
    }
  };

  const dateControl =
    overrideIso !== null || params.get("cutoff") === "1" ? (
      <button
        type="button"
        className="desk-button !text-gold"
        onClick={() =>
          setFilters({ day: null, date: null, cutoff: null, camp: null, flag: null, symbol: null })
        }
      >
        {badDate ? "日期无效" : tradeDate} · 返回日历
      </button>
    ) : (
      <TradingCalendarPicker align="right" onSelectDate={handleManualCalendarSelect} />
    );

  const exportControl =
    !hidden && primaryTab !== "signals" && !changing && panoramic ? (
      <ReviewExport key={tradeDate} data={panoramic} current={!cutoff} />
    ) : null;

  const desktopPrimarySlot = (
    <div role="group" aria-label="切换复盘主视图" className="flex items-center gap-0.5">
      <button
        type="button"
        aria-label="复盘简报"
        title="切回复盘简报"
        onClick={() => setPrimaryTab("overview")}
        className="inline-flex h-6 items-center gap-1 rounded-subtle px-1.5 text-[11px] font-semibold text-ink2 hover:bg-subtle hover:text-ink1"
      >
        <ClipboardList className="h-3 w-3" />
        <span>简报</span>
      </button>
      <button
        type="button"
        aria-label="信号复盘"
        title="切回信号复盘"
        onClick={() => setPrimaryTab("signals")}
        className="inline-flex h-6 items-center gap-1 rounded-subtle px-1.5 text-[11px] font-semibold text-ink2 hover:bg-subtle hover:text-ink1"
      >
        <Activity className="h-3 w-3" />
        <span>信号</span>
      </button>
    </div>
  );

  const desktopLhbRightSlot = (
    <>
      {dateControl}
      {exportControl}
    </>
  );

  const hasOverrideDate = overrideIso !== null || params.get("cutoff") === "1";
  const compactMobileHotmoney = primaryTab === "hotmoney" && hotmoneySub !== "lhb" && !hasOverrideDate;
  const cover = <p className="p-4 text-sm text-ink2">已开启隐私保护，复盘内容已隐藏。</p>;
  if (legacyRedirect) return null;

  return (
    <div className="pgc-workspace-frame relative flex min-h-full min-h-0 w-full flex-col bg-app lg:h-full lg:overflow-hidden">
      <FetchingBar active={needsReview && loading} />
      <div className={primaryTab === "hotmoney" ? "lg:hidden" : ""}>
        <UnderlineTabs
          ariaLabel="盘后复盘主视图"
          items={topTabs}
          activeKey={primaryTab}
          onChange={setPrimaryTab}
          className={`pgc-workspace-bar ${css.toolbar}`}
          rightSlot={
            compactMobileHotmoney ? undefined : (
              <div className={css.tools}>
                <ReviewDestinations day={tradeDate} />
                {dateControl}
                {loading && (
                  <span aria-live="polite" className="sr-only">
                    正在更新 {tradeDate}
                  </span>
                )}
                {exportControl}
              </div>
            )
          }
        />
      </div>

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
              selectedDay={tradeDate}
              changing={changing}
              isAdmin={isAdmin}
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
          data-hotmoney-desk=""
          data-preview-day={hotmoneySub === "lhb" ? cutoff : undefined}
          className="flex min-h-0 flex-1 flex-col overflow-hidden"
        >
          {hotmoneySub === "lhb" && !panoramic && (
            <HotmoneyWorkbar
              hotmoneySub={hotmoneySub}
              onChangeSub={setHotmoneySub}
              primarySlot={desktopPrimarySlot}
              rightSlot={desktopLhbRightSlot}
            />
          )}
          {hotmoneySub === "seats" ? (
            <SeatLeaderboardPanel
              hotmoneySub={hotmoneySub}
              onChangeSub={setHotmoneySub}
              desktopPrimarySlot={desktopPrimarySlot}
              desktopRightSlot={desktopLhbRightSlot}
              tradeDate={tradeDate}
              historical={Boolean(cutoff)}
              sopPicks={sopPicks}
              onInspectStock={preview}
              onSelectStock={openFullWatch}
              onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
            />
          ) : hotmoneySub === "holdings" ? (
            <HotmoneyHoldingsPanel
              hotmoneySub={hotmoneySub}
              onChangeSub={setHotmoneySub}
              desktopPrimarySlot={desktopPrimarySlot}
              desktopRightSlot={desktopLhbRightSlot}
              tradeDate={tradeDate}
              historical={Boolean(cutoff)}
              sopPicks={sopPicks}
              onSelectStock={(sym, queueCtx) => openQuickView(sym, queueCtx)}
              onAddToPlan={(sym, name) => void handleAddToPlan(sym, name)}
            />
          ) : panoramic ? (
            <DragonTigerPanel
              key={panoramic.trade_date}
              hotmoneySub={hotmoneySub}
              onChangeSub={setHotmoneySub}
              changing={changing}
              historical={!!cutoff || panoramic.dragon_tiger.data_date !== tradeDate}
              data={panoramic.dragon_tiger}
              capitalCamps={panoramic.capital_camps}
              initialCamp={urlCamp}
              initialFlag={urlFlag}
              initialSymbol={urlSymbol}
              desktopPrimarySlot={desktopPrimarySlot}
              desktopRightSlot={desktopLhbRightSlot}
              onClearUrlFilter={(keys) => {
                const patch: Record<string, null> = {};
                for (const k of keys) patch[k] = null;
                setFilters(patch);
              }}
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
