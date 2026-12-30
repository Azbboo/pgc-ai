"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ListChecks, LockKeyhole } from "lucide-react";
import { useSmallWorkspace } from "@/hooks/useNarrowScreen";
import { onAuctionRevision } from "@/lib/auctionUpdates";
import { cnSession } from "@/lib/domesticSession";
import { isReadOnlySession } from "@/lib/authSession";
import { ApiError } from "@/lib/httpClient";
import { changeTodayPlan, todayPlanQuery } from "@/lib/todayPlan";
import { mainlandSymbol } from "@/stores/stockPreview";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { EmptyState } from "@/components/shared/EmptyState";
import { PlanButton } from "@/components/trade/PlanDialog";
import type { Plan } from "@/components/trade/journal";
import { usePlans } from "@/components/trade/usePlans";
import { ArchivedPlansPane } from "./ArchivedPlansPane";
import { TodayPlanDetailPane } from "./TodayPlanDetailPane";
import { TodayPlanListPane } from "./TodayPlanListPane";
import { TodayPlanToolbar } from "./TodayPlanToolbar";
import { observeDeskClock } from "./deskClock";
import { visibleRows, type Filter, type Item, type Order, type Save } from "./model";
import css from "./Plan.module.css";

function matchesPlanId(plan: Plan, focusId: string): boolean {
  return (
    plan.id === focusId ||
    plan.id === "book:" + focusId ||
    plan.book?.plan_id === focusId ||
    Boolean(plan.shared_entries?.some((e) => e.id === focusId))
  );
}

function syntheticRowFromPlan(plan: Plan): Item {
  return {
    symbol: plan.symbol,
    name: plan.name,
    tier: "formal",
    origin_label: plan.source || "正式预案",
    sources: ["formal_plan"],
    added_at: plan.saved_at || "",
    trigger_position: "waiting",
    trigger_label: plan.status || "跟踪中",
    dist_to_trigger_pct: null,
    formal_plan_id: plan.id,
    low: plan.low,
    high: plan.high,
    stop: plan.stop,
    target: plan.target,
    note: plan.goal,
    book: (plan.book ?? null) as Item["book"],
  };
}

export function TodayPlanWorkspace({ embedded = false }: { embedded?: boolean } = {}) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.hideSymbols || s.hideResearch || s.privacyMode);
  const gate = useTerminalStore((s) => s.openGuestAuthGate);
  const params = useSearchParams();
  const day = params.get("day") || null;
  const focusPlan = params.get("focusPlan")?.trim() || null;
  const past = params.get("past") === "1";
  if (hidden) return <p className={css.empty}>个人预案已隐藏</p>;
  if (isReadOnlySession(owner, token) || !token || !owner) {
    return <section className={(embedded ? "" : "pgc-workspace-frame ") + "panel-card " + css.guest}>
      <LockKeyhole size={22}/><h1>今日预案</h1>
      <button className={css.primary} onClick={() => gate("登录后可管理今日预案")}>登录个人账户</button>
    </section>;
  }
  if (past) {
    return <ArchivedPlansPane focusPlan={focusPlan} embedded={embedded} />;
  }
  return <Desk key={owner + "/" + (day ?? "")} owner={owner} token={token} day={day} embedded={embedded}
    focusPlan={focusPlan} requested={mainlandSymbol(params.get("symbol") ?? "")}/>;
}

function Desk({ owner, token, day, requested, focusPlan, embedded }: {
  owner: string; token: string; day: string | null; requested: string; focusPlan: string | null; embedded: boolean;
}) {
  const router = useRouter();
  const client = useQueryClient();
  const small = useSmallWorkspace();
  const [filter, setFilter] = useState<Filter>("all");
  const [order, setOrder] = useState<Order>("default");
  const [tab, setTab] = useState(0);
  const [choice, choose] = useState(requested);
  const [dismissedFocus, setDismissedFocus] = useState<string | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(focusPlan);
  const localSelection = useRef("");
  const lastRequested = useRef(requested);
  const lastFocusPlan = useRef(focusPlan);
  const [detail, show] = useState(!!requested || !!focusPlan);
  const [busy, setBusy] = useState(false);
  const writing = useRef(false);
  const deskQuery = todayPlanQuery(owner, token, day);
  const { data, refetch, isError, isFetching } = useQuery(deskQuery);
  const activePlans = usePlans(false, true, true);
  const session = data?.trade_date;
  const refresh = useCallback(() => { void refetch(); }, [refetch]);

  const activeFocus = focusPlan && focusPlan !== dismissedFocus ? focusPlan : null;

  useEffect(() => {
    if (focusPlan !== lastFocusPlan.current) {
      lastFocusPlan.current = focusPlan;
      setDismissedFocus(null);
      setSelectedPlanId(focusPlan);
    }
  }, [focusPlan]);

  const matchedFormalPlan = useMemo(() => {
    if (!activeFocus || !activePlans.data) return undefined;
    return activePlans.data.find((p) => matchesPlanId(p, activeFocus));
  }, [activeFocus, activePlans.data]);

  const directDeskFocusMatch = useMemo(() => {
    if (!activeFocus || !data?.items) return undefined;
    return data.items.find(
      (r) =>
        (r.formal_plan_id &&
          (r.formal_plan_id === activeFocus ||
            "book:" + r.formal_plan_id === activeFocus ||
            r.formal_plan_id === "book:" + activeFocus)) ||
        r.book?.plan_id === activeFocus
    );
  }, [activeFocus, data?.items]);

  const focusedRow = useMemo(() => {
    if (!activeFocus || !data?.items) return undefined;
    if (matchedFormalPlan) {
      return (
        data.items.find((r) => r.symbol.toUpperCase() === matchedFormalPlan.symbol.toUpperCase()) ??
        syntheticRowFromPlan(matchedFormalPlan)
      );
    }
    return directDeskFocusMatch;
  }, [activeFocus, data?.items, matchedFormalPlan, directDeskFocusMatch]);

  const focusPending = Boolean(activeFocus && !matchedFormalPlan && !directDeskFocusMatch && activePlans.isPending);
  const focusError = Boolean(activeFocus && !matchedFormalPlan && !directDeskFocusMatch && activePlans.isError);
  const focusMissing = Boolean(
    activeFocus && !matchedFormalPlan && !directDeskFocusMatch && !activePlans.isPending && !activePlans.isError
  );
  const focusBlocked = focusPending || focusError || focusMissing;

  useEffect(() => {
    if (!activeFocus) return;
    const targetSymbol = focusedRow?.symbol ?? matchedFormalPlan?.symbol ?? "";
    if (!targetSymbol) return;
    choose(targetSymbol);
    if (matchedFormalPlan) setSelectedPlanId(matchedFormalPlan.id);
    setFilter("all");
    show(true);
  }, [activeFocus, focusedRow?.symbol, matchedFormalPlan]);

  useEffect(() => {
    if (requested === lastRequested.current) return;
    lastRequested.current = requested;
    if (localSelection.current && localSelection.current === requested) {
      localSelection.current = "";
      return;
    }
    choose(requested);
    setFilter("all");
    show(!!requested);
  }, [requested]);
  useEffect(() => {
    const today = cnSession(new Date()).day;
    const stop = [...new Set([day || today, session])].map((date) =>
      date ? onAuctionRevision(date, refresh) : undefined);
    return () => stop.forEach((unsubscribe) => unsubscribe?.());
  }, [day, session, refresh]);
  useEffect(() => observeDeskClock(day, refresh), [day, refresh]);

  const rows = visibleRows(data?.items ?? [], filter, order);
  const current = focusBlocked
    ? undefined
    : (choice ? rows.find((r) => r.symbol === choice) : undefined) ??
      (activeFocus ? focusedRow : undefined) ??
      rows[0];

  const symbolPlans = useMemo(() => {
    if (!current || !activePlans.data) return [];
    return activePlans.data.filter(
      (p) => p.symbol.toUpperCase() === current.symbol.toUpperCase() && Boolean(p.book)
    );
  }, [current, activePlans.data]);

  const activePlan = useMemo(() => {
    if (matchedFormalPlan && current && matchedFormalPlan.symbol.toUpperCase() === current.symbol.toUpperCase()) {
      const explicitChoice = selectedPlanId
        ? symbolPlans.find((p) => matchesPlanId(p, selectedPlanId))
        : undefined;
      return explicitChoice ?? matchedFormalPlan;
    }
    if (selectedPlanId) {
      const explicit = symbolPlans.find((p) => matchesPlanId(p, selectedPlanId));
      if (explicit) return explicit;
    }
    return undefined;
  }, [matchedFormalPlan, current, selectedPlanId, symbolPlans]);

  const opened = useRef("");
  useEffect(() => {
    if (!data || opened.current === requested) return;
    opened.current = requested;
    if (requested && !data.items.some((r) => r.symbol === requested)) {
      useTerminalStore.getState().openQuickView(requested);
      show(false);
    }
  }, [data, requested]);

  const clearFocusFromUrl = useCallback(
    (nextSymbol?: string) => {
      if (typeof window === "undefined") return;
      if (window.location.pathname !== "/trade" && window.location.pathname !== "/plan") return;
      const url = new URL(window.location.href);
      const hadFocus = url.searchParams.has("focusPlan");
      url.searchParams.delete("focusPlan");
      if (nextSymbol) {
        localSelection.current = nextSymbol;
        url.searchParams.set("symbol", nextSymbol);
      }
      const next = url.pathname + url.search + url.hash;
      if (hadFocus) {
        router.replace(next, { scroll: false });
      } else if (next !== window.location.pathname + window.location.search + window.location.hash) {
        window.history.replaceState(null, "", next);
      }
    },
    [router]
  );

  const selectFormalPlan = useCallback(
    (planId: string) => {
      setSelectedPlanId(planId);
      if (typeof window === "undefined") return;
      if (window.location.pathname !== "/trade" && window.location.pathname !== "/plan") return;
      const url = new URL(window.location.href);
      if (url.searchParams.has("focusPlan") || activeFocus) {
        url.searchParams.set("focusPlan", planId);
        router.replace(url.pathname + url.search + url.hash, { scroll: false });
      }
    },
    [activeFocus, router]
  );

  const select = (symbol: string) => {
    choose(symbol);
    show(true);
    if (focusPlan) {
      setDismissedFocus(focusPlan);
    }
    setSelectedPlanId(null);
    clearFocusFromUrl(symbol);
  };

  const dismissFocus = () => {
    if (focusPlan) setDismissedFocus(focusPlan);
    setSelectedPlanId(null);
    clearFocusFromUrl();
  };

  const save: Save = async (change) => {
    if (writing.current || isError || (focusBlocked && change.kind === "remove")) return false;
    const state = useTerminalStore.getState();
    writing.current = true;
    setBusy(true);
    try {
      const result = await changeTodayPlan(client, owner, change);
      if (change.kind === "add") {
        setFilter("all");
        select(result.symbols[0]);
      }
      if (change.kind === "remove" && !result.has_formal_plan ||
          change.kind === "decision" && change.body.decision === "dismiss") {
        if (change.symbol === choice) {
          choose("");
          show(false);
          const url = new URL(window.location.href);
          if ((url.pathname === "/trade" || url.pathname === "/plan") && url.searchParams.get("symbol") === change.symbol) {
            url.searchParams.delete("symbol");
            window.history.replaceState(null, "", url.pathname + url.search + url.hash);
          }
        }
      }
      if (!useTerminalStore.getState().privacyMode)
        state.pushToast({ title: result.message, tone: result.has_formal_plan ? "info" : "success" });
      return true;
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && useAuthStore.getState().authUser?.user_id === owner)
        refresh();
      if (useAuthStore.getState().authUser?.user_id === owner && !useTerminalStore.getState().privacyMode)
        state.pushToast({ title: err instanceof ApiError && err.status < 500 ? err.message : "保存未确认，请刷新核对", tone: "warn" });
      return false;
    } finally {
      writing.current = false;
      setBusy(false);
    }
  };
  if (!data || isError) return <div className={css.empty}>{isError
    ? <button onClick={refresh}>未能读取今日预案，点击重试</button> : "正在核对今日预案…"}</div>;
  const bannerPlan = activePlan ?? matchedFormalPlan;
  const focusName = bannerPlan?.name ?? focusedRow?.name ?? null;
  const showDetail = !small || (detail && (current || focusBlocked));
  return (
    <div className={(embedded ? "h-full " : "pgc-workspace-frame panel-card ") + css.desk}>
      {(!small || !showDetail) && <TodayPlanToolbar data={data} deskQueryKey={deskQuery.queryKey} save={save} busy={busy}
        refresh={refresh} refreshing={isFetching}/>}
      {activeFocus && !focusPending && (
        <div className="flex flex-wrap items-center gap-2 border-b border-hairline bg-optic/[.08] px-3 py-1.5 text-xs">
          <span>
            {focusError
              ? "未能核对指定预案，请重试"
              : focusName
                ? "已定位到 " + focusName
                : "未找到指定预案（可能已归档或删除）"}
          </span>
          {bannerPlan && !focusBlocked && (
            <PlanButton plan={bannerPlan} className="text-optic hover:underline">
              编辑此预案
            </PlanButton>
          )}
          {focusError && (
            <button
              type="button"
              className="text-optic hover:underline"
              onClick={() => void activePlans.refetch()}
            >
              重新核对
            </button>
          )}
          {focusMissing && (
            <Link
              href={"/trade?tab=plan&past=1&focusPlan=" + encodeURIComponent(activeFocus)}
              className="text-optic hover:underline"
            >
              前往历史归档查看
            </Link>
          )}
          <button
            type="button"
            className="ml-auto text-optic hover:underline"
            onClick={dismissFocus}
          >
            查看全部预案
          </button>
        </div>
      )}
      <div className={css.body}>
        {(!small || !showDetail) && <TodayPlanListPane rows={rows} filter={filter} setFilter={setFilter}
          order={order} setOrder={setOrder} save={save} busy={busy} lockRemove={focusBlocked}
          selected={current?.symbol} select={select} />}
        {showDetail && (focusPending
          ? <div className={css.empty} role="status">正在定位指定预案…</div>
          : focusError
            ? <div className={css.empty} role="alert">
                <button type="button" onClick={() => void activePlans.refetch()}>未能核对指定预案，点击重试</button>
              </div>
            : focusMissing
              ? <div className={css.empty} role="status">
                  <p>未找到指定预案（可能已归档或删除）</p>
                  <div className="mt-2 flex items-center justify-center gap-3 text-xs">
                    <Link
                      href={"/trade?tab=plan&past=1&focusPlan=" + encodeURIComponent(activeFocus!)}
                      className="text-optic hover:underline"
                    >
                      前往历史归档查看
                    </Link>
                    <button type="button" className="text-optic hover:underline" onClick={dismissFocus}>
                      查看全部预案
                    </button>
                  </div>
                </div>
              : current
                ? <TodayPlanDetailPane
                    key={current.symbol + ":" + (activePlan?.id ?? "")}
                    row={current}
                    day={data.trade_date}
                    tab={tab}
                    setTab={setTab}
                    save={save}
                    busy={busy}
                    activePlan={activePlan}
                    symbolPlans={symbolPlans}
                    onSelectPlan={selectFormalPlan}
                    back={() => show(false)}
                  />
                : <EmptyState icon={<ListChecks size={16} />} title="暂无个股预案" />)}
      </div>
    </div>
  );
}
