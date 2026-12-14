"use client";

import { useSheetField } from "@/hooks/useSheetField";

import { useScrollPlace } from "@/hooks/useScrollPlace";

import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Eye, EyeOff, FlaskConical, LockKeyhole, Plus, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import { ApiError, request } from "@/lib/httpClient";
import { HistoryPanel, RiskPanel } from "./TradeInsights";
import { acceptJournal } from "./journalCache";
import { initialBook } from "./capital";
import { BookControl } from "./BookControl";
import { TradeReport } from "./TradeReport";
import { Reconcile } from "./Reconcile";
import { TradeImport } from "./TradeImport";
import { EmptyJournal, JournalRail, JournalTotals } from "./JournalGlance";
import { TradeComposer } from "./TradeComposer";
import { DailyReview } from "./DailyReview";
import { isDiaryDay } from "./dailyModel";
import { FillsPanel, PlanList, PositionsPanel } from "./TradePanels";
import {
  tradeTime,
  collectPlans,
  labels,
  requestedPlan,
  type Account,
  type Change,
  type Direction,
  type Journal,
  type Stock,
  type TradeTab,
} from "./journal";
import css from "./TradeDesk.module.css";

type DeskProps = { userId: string; token: string };
function JournalHome({
  userId,
  token,
  selectedBook,
  setBook,
}: DeskProps & { selectedBook: string; setBook: (id: string) => void }) {
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const hidden = useTerminalStore((s) => s.privacyMode);
  const togglePrivacy = useTerminalStore((s) => s.togglePrivacyMode);
  const params = useSearchParams();
  const requested = params.get("tab");
  const action = params.get("record");
  const today = tradeTime().slice(0, 10);
  const queryDay = params.get("day");
  const diaryDay = requested === "review" && isDiaryDay(queryDay, today) ? queryDay : null;
  const spot = params.get("focusStock") ?? params.get("historyStock");
  const selectedFill =
    requested === "fills" && /^[1-9]\d{0,12}$/.test(params.get("fill") ?? "") ? Number(params.get("fill")) : 0;
  const scope = selectedFill
    ? "cn-fill/" + selectedFill
    : spot
      ? "cn-holding/" + spot
      : diaryDay
        ? "cn-review/" + diaryDay
        : action
          ? [
              "cn-record",
              action,
              params.get("plan"),
              params.get("pool_id"),
              params.get("slot"),
              params.get("version"),
            ].join("/")
          : params.has("focusPlan")
            ? "cn-plan/" + params.get("focusPlan") + "/" + params.get("past")
            : "cn-trade";
  const [account, setAccount] = useSheetField<Account>(scope + "/account", "actual");
  const [side, setSide] = useSheetField<Direction>([scope, selectedBook, account, "side"].join("/"), "buy");
  const [tab, setTab] = useSheetField<TradeTab>(
    [scope, selectedBook, account, requested, "tab"].join("/"),
    requested === "review" ||
      requested === "mistakes" ||
      requested === "plans" ||
      requested === "fills" ||
      requested === "success" ||
      requested === "history" ||
      requested === "risk" ||
      requested === "reports"
      ? requested
      : "positions"
  );
  const [chosen, setSeed] = useSheetField<Stock | undefined>(
    [scope, selectedBook, account, "chosen"].join("/"),
    undefined
  );
  const [editing, setEditing] = useSheetField([scope, selectedBook, account, "editor"].join("/"), !!action);
  const [focus, setFocus] = useState(account === "actual" ? selectedFill : 0);
  useEffect(() => {
    const key = window.location.hash.match(/^#fill-([1-9]\d{0,12})$/);
    if (requested === "fills" && !selectedFill && key) setFocus(Number(key[1]));
  }, [requested, selectedFill]);
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const cache = useQueryClient();
  const book = account === "actual" ? selectedBook : "main";
  // 日期默认跟随当天。打开复盘后锁定这一天，避免跨午夜把正在编辑的内容切到次日。
  const [pinnedDay, setDiaryDay] = useSheetField(
    [userId, scope, book, account, "review-day"].join("/"),
    diaryDay ?? ""
  );
  useEffect(() => {
    if (tab === "review" && !focus && !pinnedDay) setDiaryDay(today);
  }, [tab, focus, pinnedDay, setDiaryDay, today]);
  const day = isDiaryDay(pinnedDay, today) ? pinnedDay : today;
  const reviewDay = tab === "review" && !focus ? day : undefined;
  const queryKey = ["trade-journal", userId, account, book];
  const { data, isError, isFetching, refetch } = useQuery({
    enabled: !hidden,
    queryKey,
    queryFn: ({ signal }) =>
      request<Journal>("/user/trades?account=" + account + "&book_id=" + book, { token, signal }),
    staleTime: 15_000,
    gcTime: 0,
    retry: false,
  });
  const { element: panel } = useScrollPlace<HTMLElement>(
    !hidden && data ? ["trade", account, book, tab, focus].join("/") : ""
  );
  const save = async (event: Change) => {
    if (!data || pending || isError) return false;
    setPending(true);
    setNotice("");
    try {
      const updated = await request<Journal>("/user/trades", {
        token,
        method: "POST",
        body: JSON.stringify({ account, book_id: book, revision: data.revision, event }),
      });
      if (useAuthStore.getState().authUser?.user_id !== userId) return false;
      if (!(await acceptJournal(cache, userId, updated))) return false;
      pushToast({
        title:
          event.kind === "review" || event.kind === "daily"
            ? "复盘已保存"
            : event.kind === "void"
              ? "已撤销，持仓已重算"
              : account === "actual"
                ? "真实成交已记录"
                : "已记入模拟组合",
        tone: "success",
      });
      return true;
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        const next = (await refetch()).data;
        if (event.kind === "daily" && next?.daily[event.day]?.review_seq !== data.daily[event.day]?.review_seq)
          return false;
        if (
          event.kind === "review" &&
          next?.fills.some(
            (f) => f.seq === event.seq && f.review_seq !== data.fills.find((old) => old.seq === event.seq)?.review_seq
          )
        )
          return false;
        setNotice(
          event.kind === "fill" && event.plan
            ? "计划或账本已有更新，请重新核对关联计划与成交资料。"
            : "账本已有更新，请核对最新流水后再操作。"
        );
      } else {
        setNotice(
          err instanceof ApiError && err.status === 400
            ? err.message
            : err instanceof ApiError && err.status === 422
              ? "请核对日期、证券代码及成交数字。"
              : "未能确认保存结果，请刷新核对后重试。"
        );
      }
      return false;
    } finally {
      setPending(false);
    }
  };
  const selectAccount = (next: Account) => {
    if (pending || next === account) return;
    setAccount(next);
    setFocus(0);
    setNotice("");
  };
  const pick = (s: Stock) => {
    setSeed(s);
    setNotice("");
  };
  const focusTime = useRef(false);
  useEffect(() => {
    if (focusTime.current) {
      focusTime.current = false;
      document.querySelector<HTMLInputElement>('#trade-composer input[type="datetime-local"]')?.focus();
    }
  }, [chosen]);
  const record = (s?: Stock) => {
    if (s) pick(s);
    setEditing(true);
    document.querySelector<HTMLInputElement>("#trade-composer input[type=search]")?.focus();
  };
  const watch = (s: Stock) => {
    const st = useTerminalStore.getState();
    if (account === "paper") {
      openFullWatch(s.symbol);
      st.setChartPlan(null);
      return;
    }
    const time = "at" in s && typeof s.at === "string" ? s.at.slice(0, 10) : "";
    openFullWatch(s.symbol, { layoutMode: "single" });
    if (time) st.setKlineRange("all");
    st.setKlinePeriod("day");
    st.setKlineAdjustMode("none");
    st.setChartPlan(time ? "fill:" + time + ":" + s.symbol : "id" in s && typeof s.id === "string" ? s.id : "recent");
  };
  const positions = data?.positions ?? [];
  const fills = data?.fills ?? [];
  const plans = collectPlans(data?.plans ?? [], fills);
  const seed = chosen ?? requestedPlan(plans, params);
  const openReview = (seq: number) => open("review", seq);
  const successes = fills.filter((f) => f.success);
  const mistakes = fills.filter((f) => f.mistake);
  const available = Object.fromEntries(positions.map((p) => [p.symbol, p.quantity]));
  const planSeed = seed && "id" in seed && typeof seed.id === "string" ? seed.id : "";
  const open = (target: TradeTab, seq = 0) => {
    setFocus(seq);
    setNotice("");
    setTab(target);
  };
  const empty = tab === "positions" ? !positions.length : tab === "fills" && !fills.length;
  return (
    <div className={css.desk} data-book={account}>
      <header className={css.bar}>
        <h1 className="sr-only">我的交易</h1>
        <div className={css.segments} role="group" aria-label="交易账户">
          {(["actual", "paper"] as const).map((id) => (
            <button
              key={id}
              type="button"
              disabled={pending}
              aria-pressed={account === id}
              onClick={() => selectAccount(id)}
            >
              {labels[id]}
            </button>
          ))}
        </div>
        {account === "actual" && !hidden && (
          <BookControl owner={userId} token={token} market="CN_A" value={book} onChange={setBook} disabled={pending} />
        )}
        {account === "paper" && (
          <span role="status" className={css.practice}>
            <FlaskConical size={14} />
            仅用于研究推演
          </span>
        )}
        <span className={css.currency}>A股 · 人民币</span>
        <div className={css.tools}>
          {data && !hidden && (
            <TradeImport key={account + book} journal={data} disabled={pending || isError || isFetching} />
          )}
          <button
            type="button"
            className={"desk-button " + css.privacy}
            title={hidden ? "显示交易信息" : "隐藏交易信息"}
            aria-pressed={hidden}
            onClick={togglePrivacy}
          >
            {hidden ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
          <button
            type="button"
            className="desk-button"
            title="刷新账本"
            onClick={() => void refetch()}
            disabled={isFetching || pending || hidden}
          >
            <RefreshCw size={14} className={isFetching ? "animate-spin" : ""} />
          </button>
          <button
            type="button"
            className={css.secondary + " " + css.mobile}
            onClick={() => setEditing(!editing)}
            disabled={hidden || !data}
          >
            {editing ? <ArrowLeft size={14} /> : <Plus size={14} />}
            {editing ? "返回" : "记一笔"}
          </button>
        </div>
      </header>
      {data && !hidden && params.has("record") && !seed && (
        <p role="status" className="bg-gold/10 px-4 py-2 text-gold">
          {params.has("version")
            ? "计划版本已变动，请从计划列表重新核对。"
            : "未找到唯一匹配的计划，请从计划列表重新选择。"}{" "}
          <button className="text-optic" onClick={() => open("plans")}>
            查看计划
          </button>
        </p>
      )}
      {notice && (
        <p role="alert" className="bg-gold/10 px-4 py-2 text-gold">
          {notice}
        </p>
      )}
      {isError && (
        <p role="alert" className="bg-gold/10 px-4 py-2 text-gold">
          账本读取失败，暂时无法记账。
          <button onClick={() => void refetch()} className="underline">
            重新读取
          </button>
        </p>
      )}
      {hidden ? (
        <div className="m-auto text-center">
          <EyeOff size={30} className="mx-auto mb-3 text-ink2" />
          <p>交易信息已隐藏</p>
          <button className={"mt-4 " + css.secondary} onClick={togglePrivacy}>
            显示交易信息
          </button>
        </div>
      ) : !data ? (
        <div className="m-auto text-ink2">{isError ? "请检查登录状态或稍后重试" : "正在读取个人账本…"}</div>
      ) : (
        <div className={css.body} data-editing={editing}>
          <JournalRail data={data} plans={plans} active={planSeed} pick={pick} open={open} />
          <section ref={panel} className={css.contents}>
            {tab !== "review" && tab !== "reports" && <JournalTotals data={data} />}
            <UnderlineTabs<TradeTab>
              items={[
                { key: "positions", label: "持仓", badge: positions.length },
                { key: "fills", label: "成交", badge: fills.length },
                { key: "plans", label: "计划" },
                { key: "review", label: "复盘" },
                { key: "risk", label: "风险" },
                { key: "history", label: "档案" },
                { key: "reports", label: "报告" },
                { key: "mistakes", label: "错题" },
                { key: "success", label: "成功案例" },
              ]}
              activeKey={tab}
              onChange={open}
              ariaLabel="我的交易"
            />
            {["positions", "history"].includes(tab) && (
              <Reconcile key={account + book} journal={data} disabled={pending || isError || isFetching} />
            )}
            {tab === "review" && !focus && (
              <DailyReview
                key={account + book}
                journal={data}
                save={save}
                pending={pending || isError}
                record={() => record()}
                day={day}
                select={setDiaryDay}
              />
            )}
            {tab === "review" && !!focus && (
              <button className="m-3 text-optic" onClick={() => setFocus(0)}>
                返回三分钟复盘
              </button>
            )}
            {tab === "success" && (
              <div className="space-y-1 p-4">
                <h2 className="text-sm font-semibold">成功案例 · {successes.length} 笔</h2>
                <p className="leading-5 text-ink2">在逐笔复盘中主动标记值得复用的经验，亏损交易也可收录。</p>
              </div>
            )}
            {tab === "mistakes" && (
              <div className="space-y-1 border-b border-hairline p-4">
                <h2 className="text-sm font-semibold">交易错题 · {mistakes.length} 笔</h2>
                <p className="leading-5 text-ink2">
                  只收录你主动标记的交易。在「成交」里点「复盘与更正」，选择偏差类型并保存。
                </p>
              </div>
            )}
            {tab === "fills" && focus > 0 && !fills.some((f) => f.seq === focus) && (
              <p role="status" className="px-4 py-2 text-gold">
                这笔成交已撤销或不在当前组合。
              </p>
            )}
            {empty ? (
              <EmptyJournal data={data} tab={tab} record={() => record()} history={() => open("history")} />
            ) : tab === "risk" ? (
              <RiskPanel journal={data} watch={watch} review={openReview} />
            ) : tab === "reports" ? (
              <TradeReport key={account} journal={data} review={openReview} />
            ) : tab === "history" ? (
              <HistoryPanel journal={data} watch={watch} review={openReview} />
            ) : tab === "positions" ? (
              <PositionsPanel key={account} journal={data} selected={seed?.symbol} pick={record} watch={watch} />
            ) : tab === "plans" ? (
              <PlanList journal={data} plans={plans} pick={record} watch={watch} />
            ) : (
              <FillsPanel
                key={account + book + tab + focus}
                records={data.fills}
                journal={
                  tab === "mistakes"
                    ? { ...data, fills: mistakes }
                    : tab === "success"
                      ? { ...data, fills: successes }
                      : data
                }
                focus={focus}
                pick={record}
                watch={watch}
                save={save}
                pending={pending || isError}
                review={tab === "review"}
              />
            )}
          </section>
          <aside id="trade-composer">
            <TradeComposer
              key={[account, book, seed?.symbol, planSeed, side, reviewDay].join(".")}
              reviewDay={reviewDay}
              account={account}
              book={book}
              side={side}
              setSide={setSide}
              available={available}
              seed={seed}
              plans={plans}
              initialPlan={planSeed}
              pending={pending || isError}
              save={save}
              pick={(row) => {
                focusTime.current = true;
                pick(row);
              }}
              hidden={hidden}
              onDone={() => {
                panel.current?.scrollTo({ top: 0 });
                setTab("fills");
                setEditing(false);
              }}
            />
          </aside>
        </div>
      )}
    </div>
  );
}

function JournalScope(props: DeskProps) {
  const params = useSearchParams();
  const [selectedBook, setBook] = useSheetField(
    "cn-book/" + (params.has("book") ? params.toString() : ""),
    initialBook(params.get("book"))
  );
  return <JournalHome key={selectedBook} {...props} selectedBook={selectedBook} setBook={setBook} />;
}

export function TradeWorkspace() {
  const userId = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const params = useSearchParams();
  if (!token || !userId)
    return (
      <section className="m-auto max-w-sm rounded-[var(--desk-round)] border border-line-strong bg-panel p-8 text-center text-sm">
        <LockKeyhole className="mx-auto mb-3 text-ink2" size={26} />
        <h1 className="mb-2 font-semibold">我的交易</h1>
        <p className="mb-5 text-xs text-ink2">登录后可管理个人计划、记录成交与复盘。</p>
        <Link
          className="inline-flex items-center rounded-[5px] bg-optic px-4 py-2 text-xs font-semibold text-[var(--control-ink)] hover:brightness-105"
          href="/login?next=/trade"
        >
          登录查看
        </Link>
      </section>
    );
  return <JournalScope key={userId + ":" + params.toString()} userId={userId} token={token} />;
}
