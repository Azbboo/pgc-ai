"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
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
import { usePlans } from "@/components/trade/usePlans";
import { ArchivedPlansPane } from "./ArchivedPlansPane";
import { TodayPlanDetailPane } from "./TodayPlanDetailPane";
import { TodayPlanListPane } from "./TodayPlanListPane";
import { TodayPlanToolbar } from "./TodayPlanToolbar";
import { observeDeskClock } from "./deskClock";
import { visibleRows, type Filter, type Order, type Save } from "./model";
import css from "./Plan.module.css";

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
  const client = useQueryClient();
  const small = useSmallWorkspace();
  const [filter, setFilter] = useState<Filter>("all");
  const [order, setOrder] = useState<Order>("default");
  const [tab, setTab] = useState(0);
  const [choice, choose] = useState(requested);
  const [dismissedFocus, setDismissedFocus] = useState<string | null>(null);
  const localSelection = useRef("");
  const lastRequested = useRef(requested);
  const [detail, show] = useState(!!requested || !!focusPlan);
  const [busy, setBusy] = useState(false);
  const writing = useRef(false);
  const { data, refetch, isError, isFetching } = useQuery(todayPlanQuery(owner, token, day));
  const activePlans = usePlans(false, Boolean(focusPlan), true);
  const session = data?.trade_date;
  const refresh = useCallback(() => { void refetch(); }, [refetch]);

  const activeFocus = focusPlan && focusPlan !== dismissedFocus ? focusPlan : null;
  const matchedFormalPlan = useMemo(() => {
    if (!activeFocus || !activePlans.data) return undefined;
    return activePlans.data.find(
      (p) =>
        p.id === activeFocus ||
        p.id === "book:" + activeFocus ||
        p.symbol.toUpperCase() === activeFocus.toUpperCase() ||
        p.shared_entries?.some((e) => e.id === activeFocus)
    );
  }, [activeFocus, activePlans.data]);

  const focusedRow = useMemo(() => {
    if (!activeFocus || !data?.items) return undefined;
    const direct = data.items.find(
      (r) =>
        (r.formal_plan_id && (r.formal_plan_id === activeFocus || "book:" + r.formal_plan_id === activeFocus)) ||
        r.symbol.toUpperCase() === activeFocus.toUpperCase()
    );
    if (direct) return direct;
    if (matchedFormalPlan) {
      return data.items.find((r) => r.symbol.toUpperCase() === matchedFormalPlan.symbol.toUpperCase());
    }
    return undefined;
  }, [activeFocus, data?.items, matchedFormalPlan]);

  useEffect(() => {
    if (!activeFocus) return;
    const targetSymbol = focusedRow?.symbol ?? matchedFormalPlan?.symbol ?? "";
    if (!targetSymbol) return;
    choose(targetSymbol);
    setFilter("all");
    show(true);
  }, [activeFocus, focusedRow?.symbol, matchedFormalPlan?.symbol]);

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
  const current = rows.find((r) => r.symbol === choice) ?? focusedRow ?? rows[0];
  const opened = useRef("");
  useEffect(() => {
    if (!data || opened.current === requested) return;
    opened.current = requested;
    if (requested && !data.items.some((r) => r.symbol === requested)) {
      useTerminalStore.getState().openQuickView(requested);
      show(false);
    }
  }, [data, requested]);
  const select = (symbol: string) => {
    choose(symbol);
    show(true);
    if ((window.location.pathname === "/trade" || window.location.pathname === "/plan") && symbol !== requested) {
      const url = new URL(window.location.href);
      localSelection.current = symbol;
      url.searchParams.set("symbol", symbol);
      window.history.replaceState(null, "", url.pathname + url.search + url.hash);
    }
  };
  const save: Save = async (change) => {
    if (writing.current || isError) return false;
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
  const focusResolved = !activeFocus || Boolean(focusedRow || matchedFormalPlan || !activePlans.isPending);
  const focusName = focusedRow?.name ?? matchedFormalPlan?.name ?? null;
  const showDetail = !small || (detail && current);
  return (
    <div className={(embedded ? "h-full " : "pgc-workspace-frame panel-card ") + css.desk}>
      {(!small || !showDetail) && <TodayPlanToolbar data={data} save={save} busy={busy}
        refresh={refresh} refreshing={isFetching}/>}
      {activeFocus && focusResolved && (
        <div className="flex flex-wrap items-center gap-2 border-b border-hairline bg-optic/[.08] px-3 py-1.5 text-xs">
          <span>
            {focusName ? "已定位到 " + focusName : "原预案已变动或归档"}
          </span>
          {!focusedRow && matchedFormalPlan && (
            <PlanButton plan={matchedFormalPlan} className="text-optic hover:underline">
              查看/编辑正式预案
            </PlanButton>
          )}
          {!focusName && (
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
            onClick={() => setDismissedFocus(activeFocus)}
          >
            查看全部预案
          </button>
        </div>
      )}
      <div className={css.body}>
        {(!small || !showDetail) && <TodayPlanListPane rows={rows} filter={filter} setFilter={setFilter}
          order={order} setOrder={setOrder} save={save} busy={busy} selected={current?.symbol} select={select} />}
        {showDetail && (current
          ? <TodayPlanDetailPane key={current.symbol} row={current} day={data.trade_date} tab={tab}
              setTab={setTab} save={save} busy={busy} back={() => show(false)}/>
          : <EmptyState icon={<ListChecks size={16} />} title="暂无个股预案" />)}
      </div>
    </div>
  );
}
