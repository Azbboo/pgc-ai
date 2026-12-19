"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ListChecks, LockKeyhole } from "lucide-react";
import { useSmallWorkspace } from "@/hooks/useNarrowScreen";
import { onAuctionRevision } from "@/lib/auctionUpdates";
import { cnSession } from "@/lib/domesticSession";
import { ApiError } from "@/lib/httpClient";
import { changeTodayPlan, todayPlanQuery } from "@/lib/todayPlan";
import { mainlandSymbol } from "@/stores/stockPreview";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { TodayPlanDetailPane } from "./TodayPlanDetailPane";
import { TodayPlanListPane } from "./TodayPlanListPane";
import { TodayPlanToolbar } from "./TodayPlanToolbar";
import { visibleRows, type Filter, type Order, type Save } from "./model";
import css from "./Plan.module.css";

export function TodayPlanWorkspace() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.hideSymbols || s.hideResearch || s.privacyMode);
  const gate = useTerminalStore((s) => s.openGuestAuthGate);
  const params = useSearchParams();
  const day = params.get("day") || null;
  if (hidden) return <p className={css.empty}>隐私遮挡中，关闭后可核对个人预案。</p>;
  if (!token || !owner || owner === "user-demo-trader") {
    return <section className={css.guest}>
      <LockKeyhole size={22}/><h1>今日预案作战台</h1>
      <p>登录个人账户后，可添加观察股、核对 09:25 竞价，记录买区和防守价。</p>
      <button className={css.primary} onClick={() => gate("登录后可管理今日预案")}>登录个人账户</button>
    </section>;
  }
  return <Desk key={owner + "/" + day} owner={owner} token={token} day={day}
    requested={mainlandSymbol(params.get("symbol") ?? "")}/>;
}

function Desk({ owner, token, day, requested }: {
  owner: string; token: string; day: string | null; requested: string;
}) {
  const client = useQueryClient();
  const small = useSmallWorkspace();
  const [filter, setFilter] = useState<Filter>("all");
  const [order, setOrder] = useState<Order>("default");
  const [tab, setTab] = useState(0);
  const [choice, choose] = useState(requested);
  const localSelection = useRef("");
  const [detail, show] = useState(!!requested);
  const [busy, setBusy] = useState(false);
  const writing = useRef(false);
  const { data, refetch, isError, isFetching } = useQuery(todayPlanQuery(owner, token, day));
  const session = data?.trade_date;
  const refresh = useCallback(() => { void refetch(); }, [refetch]);
  useEffect(() => {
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
  useEffect(() => {
    const now = cnSession(new Date());
    if (day && day !== now.day) return;
    let previous = now;
    let last = Date.now();
    const timer = window.setInterval(() => {
      const next = cnSession(new Date());
      const rollover = next.day !== previous.day;
      const close = previous.minute < 905 && next.minute >= 905;
      previous = next;
      const auction = next.minute >= 555 && next.minute < 570;
      const active = next.minute >= 570 && next.minute <= 690 || next.minute >= 780 && next.minute < 905;
      if (rollover || (next.state === "trading" && (close ||
          ((auction || active) && Date.now() - last >= (auction ? 14_000 : 29_000))))) {
        last = Date.now();
        if (document.visibilityState === "visible") refresh();
      }
    }, 15_000);
    return () => window.clearInterval(timer);
  }, [day, refresh]);

  const rows = visibleRows(data?.items ?? [], filter, order);
  const current = rows.find((r) => r.symbol === choice) ?? rows[0];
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
    if (window.location.pathname === "/plan" && symbol !== requested) {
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
          if (url.pathname === "/plan" && url.searchParams.get("symbol") === change.symbol) {
            url.searchParams.delete("symbol");
            window.history.replaceState(null, "", url.pathname + url.search + url.hash);
          }
        }
      }
      if (!useTerminalStore.getState().privacyMode)
        state.pushToast({ title: result.message, tone: result.has_formal_plan ? "info" : "success" });
      return true;
    } catch (err) {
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
  const showDetail = !small || (detail && current);
  return (
    <div className={css.desk}>
      {(!small || !showDetail) && <TodayPlanToolbar data={data} save={save} busy={busy}
        refresh={refresh} refreshing={isFetching}/>}
      <div className={css.body}>
        {(!small || !showDetail) && <TodayPlanListPane rows={rows} filter={filter} setFilter={setFilter}
          order={order} setOrder={setOrder} save={save} busy={busy} selected={current?.symbol} select={select} />}
        {showDetail && (current
          ? <TodayPlanDetailPane key={current.symbol} row={current} day={data.trade_date} tab={tab}
              setTab={setTab} save={save} busy={busy} back={() => show(false)}/>
          : <section className={css.empty}><ListChecks size={26}/><h2>选择一只股票核对预案</h2>
              <p>先看竞价和盘中强弱，再在图上核对买区、防守和目标。</p></section>)}
      </div>
    </div>
  );
}
