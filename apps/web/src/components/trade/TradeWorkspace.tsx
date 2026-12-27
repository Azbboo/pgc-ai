"use client";

import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";

import { useEffect, useRef, useState } from "react";
import { EyeOff, LockKeyhole } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { sanitizeNextUrl } from "@/lib/authRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { useMobileWorkspace } from "@/hooks/useNarrowScreen";
import { TradeFilters, TradeNavigation } from "./TradeNavigation";
import { HistoryPanel, RiskPanel } from "./TradeInsights";
import { FetchingBar } from "@/components/shared/FetchingBar";
import { useTradeJournal } from "./useTradeJournal";
import { initialBook } from "./capital";
import { TradeReport } from "./TradeReport";
import { Reconcile } from "./Reconcile";
import { EmptyJournal, JournalTotals } from "./JournalGlance";
import { TradeComposer } from "./TradeComposer";
import { DailyReview } from "./DailyReview";
import { isDiaryDay } from "./dailyModel";
import { setFilters } from "@/components/theme/discoveryRoute";
import { TodayPlanWorkspace } from "@/components/plan/TodayPlanWorkspace";
import { FillsPanel, PositionsPanel } from "./TradePanels";
import {
  tradeTime,
  collectPlans,
  initialTradeTab,
  requestedPlan,
  type Account,
  type Direction,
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
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const togglePrivacy = useTerminalStore((s) => s.togglePrivacyMode);
  const pathname = usePathname() || "/trade";
  const router = useRouter();
  const params = useSearchParams();
  const fullSearch = params.toString();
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
  const urlAccountParam = params.get("account") ?? params.get("mode");
  const explicitAccount: Account | null =
    urlAccountParam === "paper" || params.get("book") === "paper"
      ? "paper"
      : urlAccountParam === "actual" || params.has("book")
        ? "actual"
        : null;
  const [savedAccount, setSavedAccount] = useSheetField<Account>(scope + "/account", explicitAccount ?? "actual");
  const pendingAccountRef = useRef<{ fromSearch: string; account: Account } | null>(null);
  const [, bumpAccountTick] = useState(0);
  if (pendingAccountRef.current && pendingAccountRef.current.fromSearch !== fullSearch) {
    pendingAccountRef.current = null;
  }
  const account: Account =
    pendingAccountRef.current && pendingAccountRef.current.fromSearch === fullSearch
      ? pendingAccountRef.current.account
      : (explicitAccount ?? savedAccount);
  useEffect(() => {
    if (explicitAccount && !pendingAccountRef.current && explicitAccount !== savedAccount) {
      setSavedAccount(explicitAccount);
    }
  }, [explicitAccount, savedAccount, setSavedAccount]);
  const [side, setSide] = useSheetField<Direction>([scope, selectedBook, account, "side"].join("/"), "buy");
  const defaultTab: TradeTab = action
    ? "fills"
    : params.get("historyStock")
      ? "history"
      : params.get("focusStock")
        ? "positions"
        : "plan";
  const [savedTab, setSavedTab] = useSheetField<TradeTab>([scope, selectedBook, account, "tab"].join("/"), defaultTab);
  // An explicit deep link must win even if this sheet previously switched to another section.
  const [linkedTab, setLinkedTab] = useState(() => initialTradeTab(requested));
  useEffect(() => {
    if (requested) setLinkedTab(initialTradeTab(requested));
  }, [requested]);
  const tab = requested ? linkedTab : savedTab;
  const setTab = (next: TradeTab) => {
    setLinkedTab(next);
    setSavedTab(next);
    setFilters({ tab: next });
  };
  const [chosen, setSeed] = useSheetField<Stock | undefined>(
    [scope, selectedBook, account, "chosen"].join("/"),
    undefined
  );
  const [editing, setEditing] = useSheetField([scope, selectedBook, account, requested, "editor"].join("/"), !!action);
  const mobile = useMobileWorkspace();
  const [collapsed, setCollapsed] = useSheetField([scope, selectedBook, account, "collapsed"].join("/"), false);
  const composerOpen = !hidden && (mobile ? editing : !collapsed);
  const [focus, setFocus] = useState(account === "actual" ? selectedFill : 0);
  const lastSelectedFill = useRef(selectedFill);
  useEffect(() => {
    if (selectedFill !== lastSelectedFill.current) {
      lastSelectedFill.current = selectedFill;
      if (account === "actual" && selectedFill > 0) setFocus(selectedFill);
    }
  }, [account, selectedFill]);
  useEffect(() => {
    const key = window.location.hash.match(/^#fill-([1-9]\d{0,12})$/);
    if (requested === "fills" && !selectedFill && key) setFocus(Number(key[1]));
  }, [requested, selectedFill]);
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
  const { data, isError, isFetching, isPlaceholderData: changing, refetch, pending, save, notice, setNotice } = useTradeJournal({
    userId, token, account, book, hidden,
  });
  const { element: panel } = useScrollPlace<HTMLElement>(
    !hidden && !changing && data ? ["trade", account, book, tab, focus].join("/") : ""
  );
  const selectAccount = (next: Account) => {
    if (pending || next === account) return;
    setSavedAccount(next);
    pendingAccountRef.current = { fromSearch: fullSearch, account: next };
    bumpAccountTick((n) => n + 1);
    const nextParams = new URLSearchParams(fullSearch);
    nextParams.delete("account");
    nextParams.delete("mode");
    if (next === "paper") {
      nextParams.set("book", "paper");
    } else if (nextParams.get("book") === "paper") {
      if (selectedBook && selectedBook !== "main") nextParams.set("book", selectedBook);
      else nextParams.delete("book");
    }
    const nextQs = nextParams.toString();
    if (nextQs !== fullSearch) {
      router.replace(pathname + (nextQs ? "?" + nextQs : ""), { scroll: false });
    }
    setFocus(0);
    setNotice("");
  };
  const pick = (s: Stock) => {
    setSeed(s);
    setNotice("");
  };
  const composer = useRef<HTMLElement>(null);
  const nextField = useRef<"search" | "datetime-local" | null>(null);
  const focusComposer = () => {
    if (!nextField.current) return;
    composer.current?.querySelector<HTMLInputElement>(`input[type="${nextField.current}"]`)?.focus();
    nextField.current = null;
  };
  useEffect(() => {
    if (composerOpen) focusComposer();
  }, [chosen, composerOpen]);
  const record = (s?: Stock) => {
    nextField.current = s ? "datetime-local" : "search";
    if (s) pick(s);
    if (mobile) setEditing(true);
    else setCollapsed(false);
    if (composerOpen && (!s || s === chosen)) focusComposer();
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
    if (mobile) setEditing(false);
  };
  const empty = tab === "positions" ? !positions.length : tab === "fills" && !fills.length;
  return (
    <div className={"relative " + css.desk} data-book={account}>
      <FetchingBar active={!hidden && isFetching} />
      <TradeNavigation
        tab={tab}
        open={open}
        journal={changing ? undefined : data}
        account={account}
        selectAccount={selectAccount}
        userId={userId}
        token={token}
        book={book}
        setBook={(id) => {
          setFocus(0);
          setNotice("");
          setBook(id);
        }}
        pending={pending}
        refreshing={isFetching}
        failed={isError}
        refresh={() => void refetch()}
        hidden={hidden}
        togglePrivacy={togglePrivacy}
        expanded={!!data && composerOpen}
        mobile={mobile}
        toggleComposer={() => {
          if (!composerOpen) record();
          else if (mobile) setEditing(false);
          else setCollapsed(true);
        }}
      />
      {data && !changing && !hidden && params.has("record") && !seed && (
        <p role="status" className="bg-gold/10 px-4 py-2 text-gold">
          {params.has("version")
            ? "预案版本有变，请重新核对。"
            : "未能匹配唯一预案，请重新选择。"}{" "}
          <button className="text-optic" onClick={() => open("plan")}>
            查看预案
          </button>
        </p>
      )}
      {!hidden && notice && (
        <p role="alert" className="bg-gold/10 px-4 py-2 text-gold">
          {notice}
        </p>
      )}
      {!hidden && isError && (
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
      ) : tab === "plan" ? (
        <div className="min-h-0 flex-1 overflow-hidden">
          <TodayPlanWorkspace embedded />
        </div>
      ) : !data ? (
        <div className="m-auto text-ink2">{isError ? "请检查登录状态或稍后重试" : "正在读取个人账本…"}</div>
      ) : (
        <div key={data.account + "/" + (data.book_id ?? "main")} inert={changing} className={css.body} data-editing={editing} data-composer-collapsed={collapsed}>
          <section ref={panel} className={css.contents}>
            <TradeFilters tab={tab} open={open} total={fills.length} mistakes={mistakes.length} successes={successes.length} />
            {tab !== "review" && tab !== "reports" && <JournalTotals data={data} />}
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
            {tab === "success" && !successes.length && (
              <p className="p-4 text-ink2">暂无成功案例，可在逐笔复盘中标记。</p>
            )}
            {tab === "mistakes" && !mistakes.length && (
              <p className="p-4 text-ink2">暂无交易错题，可在「复盘与更正」中标记偏差。</p>
            )}
            {tab === "fills" && focus > 0 && !fills.some((f) => f.seq === focus) && (
              <p role="status" className="px-4 py-2 text-gold">
                这笔成交已撤销或不在当前组合。
              </p>
            )}
            {empty ? (
              <EmptyJournal data={data} tab={tab} composerOpen={composerOpen} record={() => record()} history={() => open("history")} />
            ) : tab === "risk" ? (
              <RiskPanel journal={data} watch={watch} review={openReview} />
            ) : tab === "reports" ? (
              <TradeReport key={account} journal={data} review={openReview} />
            ) : tab === "history" ? (
              <HistoryPanel journal={data} watch={watch} review={openReview} />
            ) : tab === "positions" ? (
              <PositionsPanel key={account} journal={data} selected={seed?.symbol} pick={record} watch={watch} />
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
          <aside id="trade-composer" ref={composer}>
            <TradeComposer
              key={[data.account, data.book_id, seed?.symbol, planSeed, side, reviewDay].join(".")}
              reviewDay={reviewDay}
              account={data.account}
              book={data.book_id ?? "main"}
              side={side}
              setSide={setSide}
              available={available}
              seed={seed}
              plans={plans}
              initialPlan={planSeed}
              pending={pending || isError}
              save={save}
              pick={(row) => {
                nextField.current = "datetime-local";
                pick(row);
              }}
              hidden={hidden}
              onDone={() => {
                panel.current?.scrollTo({ top: 0 });
                open("fills");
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
  const fullSearch = params.toString();
  const hasExplicitBook = params.has("book");
  const urlBook = params.get("book");
  const explicitBook = hasExplicitBook ? initialBook(urlBook) : null;
  const [selectedBook, setSelectedBook] = useSheetField("cn-book", explicitBook ?? "main");
  const pendingBookRef = useRef<{ fromSearch: string; fromUrl: string | null; book: string } | null>(null);
  const [, bumpBookTick] = useState(0);

  // Clear pending dropdown choice synchronously once URL changes (full search or book),
  // so re-entering ?book=A after A -> B -> A without unmounting never resurrects B.
  if (
    pendingBookRef.current &&
    (pendingBookRef.current.fromSearch !== fullSearch || pendingBookRef.current.fromUrl !== urlBook)
  ) {
    pendingBookRef.current = null;
  }

  const effectiveBook =
    (pendingBookRef.current && pendingBookRef.current.fromSearch === fullSearch
      ? pendingBookRef.current.book
      : (explicitBook ?? selectedBook)) || "main";

  useEffect(() => {
    if (explicitBook && !pendingBookRef.current && explicitBook !== selectedBook) {
      setSelectedBook(explicitBook);
    }
  }, [explicitBook, selectedBook, setSelectedBook]);

  const handleBookChange = (id: string) => {
    const normalized = initialBook(id);
    setSelectedBook(normalized);
    pendingBookRef.current = { fromSearch: fullSearch, fromUrl: urlBook, book: normalized };
    bumpBookTick((n) => n + 1);
    setFilters({ book: normalized === "main" ? null : normalized });
  };
  return <JournalHome {...props} selectedBook={effectiveBook} setBook={handleBookChange} />;
}

export function TradeWorkspace() {
  const userId = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const pathname = usePathname() || "/trade";
  const params = useSearchParams();
  if (!token || !userId) {
    const qs = params.toString();
    const rawNext = pathname + (qs ? "?" + qs : "");
    const safeNext = sanitizeNextUrl(rawNext);
    return (
      <section className="m-auto max-w-sm rounded-card border border-line-strong bg-panel p-8 text-center text-sm">
        <LockKeyhole className="mx-auto mb-3 text-ink2" size={26} />
        <h1 className="mb-2 font-semibold">计划与账本</h1>
        <p className="mb-5 text-xs text-ink2">登录后可管理今日预案、记成交和复盘。</p>
        <Link
          className="inline-flex items-center rounded-subtle bg-optic px-4 py-2 text-xs font-semibold text-[var(--control-ink)] hover:brightness-105"
          href={"/login?" + new URLSearchParams({ next: safeNext })}
        >
          登录查看
        </Link>
      </section>
    );
  }
  return <JournalScope key={userId} userId={userId} token={token} />;
}
