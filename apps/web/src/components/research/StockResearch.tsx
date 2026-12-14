"use client";

import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";

import { useResearchPreferences } from "@/hooks/useResearchPreferences";
import { useStudy } from "@/hooks/useStudy";
import type { ApiSelectionRef } from "@pgc-ai/api-contract";
import { latestResearch, stockFromLink } from "@/lib/decisionSource";
import { ApiError } from "@/lib/httpClient";
import { useRouter, useSearchParams } from "next/navigation";
import { useResearchDrafts } from "@/stores/researchDrafts";
import { setFilters } from "@/components/theme/discoveryRoute";
import { challengeBackground, draftKey, horizons, periods } from "./notebookModel";
import { EventLane } from "./EventLane";
import { dailyEvidence, dailyOrigin, quoteEvidence, researchBar } from "./priceEvidence";
import { DecisionLog } from "./DecisionLog";
import type { ResearchEvent, ResearchHorizon } from "@/lib/researchNotesApi";
import Link from "next/link";
import { useState } from "react";
import {
  ArrowLeft,
  ArrowUpRight,
  BookOpenText,
  ChevronRight,
  FilePenLine,
  NotebookTabs,
  RefreshCw,
  Search,
  Telescope,
  UsersRound,
} from "lucide-react";
import { observedAmount } from "@/lib/klineHelpers";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { api } from "@/lib/api";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { StockIntelTab } from "@/components/workstation/StockIntelTab";
import { useChartQuote } from "@/components/workstation/useChartQuote";
import { Notebook } from "./Notebook";
import type { UniversalKlineResponse } from "@/types/terminal";

const TABS = [
  ["compose", "写笔记", FilePenLine],
  ["mine", "个人档案", NotebookTabs],
  ["tasks", "跟踪任务", Telescope],
  ["circle", "圈内分享", UsersRound],
] as const;
type Mode = (typeof TABS)[number][0];
const tabRow = "flex h-9 shrink-0 gap-0.5 overflow-x-auto border-b border-hairline px-2 [scrollbar-width:none]";
const tabButton =
  "relative inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap px-2.5 text-xs text-ink2 hover:text-ink1 aria-pressed:font-semibold aria-pressed:text-ink1 aria-pressed:after:absolute aria-pressed:after:inset-x-2 aria-pressed:after:bottom-0 aria-pressed:after:h-0.5 aria-pressed:after:rounded-t-sm aria-pressed:after:bg-optic";

function Evidence({ data }: { data: UniversalKlineResponse }) {
  const last = data.bars.at(-1);
  const bar = researchBar(data);
  const turnover = observedAmount(bar);
  const showIndustry = useTerminalStore((s) => s.jumpToThemeSector);
  const basis = data.adj_applied ? "前复权" : "未复权";
  const { momentum, gap } = dailyEvidence(bar ? data.bars : []);
  const direction = gap == null || gap === 0 ? "before:bg-gold" : gap > 0 ? "before:bg-up" : "before:bg-down";
  return (
    <>
      <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1">
        <h1 className="text-xl font-bold">{data.name || data.code}</h1>
        <span className="font-mono-num text-sm text-ink2">{data.code}</span>
        {data.industry && (
          <button
            className="flex items-center gap-1 text-xs text-optic"
            onClick={() => showIndustry(data.industry)}
          >
            {data.industry}
            <ArrowUpRight size={14} />
          </button>
        )}
        <span className="ml-auto text-xs text-ink2">
          {basis} · {dailyOrigin(data)} ·{" "}
          <time className="font-mono-num">{last?.iso?.slice(0, 10) ?? "暂无日线"}</time>
        </span>
      </div>
      <dl
        className={`relative grid grid-cols-2 gap-y-2 overflow-hidden divide-x divide-hairline rounded-[var(--subtle-radius)] border border-line-strong bg-rail/80 py-2.5 pl-[3px] before:absolute before:inset-y-0 before:left-0 before:w-[3px] min-[360px]:grid-cols-4 max-[359px]:[&>div:nth-child(3)]:border-l-0 ${direction}`}
      >
        {[
          ["最新日线价", bar && bar.c > 0 ? fmtPrice(bar.c) : "—"],
          ["近五日", fmtPct(momentum)],
          ["偏离二十日线", fmtPct(gap)],
          ["成交额", turnover != null && turnover > 0 ? fmtPrice(turnover) + " 亿" : "—"],
        ].map(([key, value]) => (
          <div className="min-w-0 px-1.5 sm:px-3" key={key}>
            <dt className="text-[11px] text-ink2">{key}</dt>
            <dd
              className={`font-mono-num mt-1 text-[13px] font-semibold [overflow-wrap:anywhere] sm:text-[17px] ${value.startsWith("+") ? "text-up" : value.startsWith("-") && value !== "--" ? "text-down" : ""}`}
            >
              {value}
            </dd>
          </div>
        ))}
      </dl>
      <div className="my-2 space-y-1.5 text-xs leading-5">
        <p className="border-l-2 border-optic pl-2.5">
          <span className="mr-2 font-medium text-optic">行情证据</span>
          {last && !bar
            ? "当日成交或日线价未核实，暂不引用。"
            : gap == null
              ? "样本不足，无法比较二十日线。"
              : gap > 0
                ? "最新日线价位于二十日均线上方。"
                : gap === 0
                  ? "最新日线价与二十日均线持平。"
                  : "最新日线价低于二十日均线。"}
        </p>
        <p className="border-l-2 border-gold pl-2.5">
          <span className="mr-2 font-medium text-gold">交叉核验</span>
          {momentum == null || gap == null
            ? "五日涨幅按参考昨收逐日计算。缺少成交、交易日或参考价格时，相应指标暂缺。"
            : gap * momentum < 0
              ? "近五日涨跌方向与均线位置有分歧，需核对同业及成交变化。"
              : "涨跌幅与均线来自同一组价格，不能算作两条独立证据。"}
        </p>
      </div>
    </>
  );
}

export function StockResearch({
  initial = "compose",
  sourceEvidence,
  sourceHref,
  sourceDay,
  selection,
}: {
  initial?: Mode;
  sourceEvidence?: string;
  sourceHref?: string;
  sourceDay?: string;
  selection?: ApiSelectionRef;
}) {
  const router = useRouter();
  const params = useSearchParams();
  const focus = params.get("event") ?? undefined;
  const symbol = useTerminalStore((s) => s.activeSymbol);
  const trail = params.get("decisions") === "1";
  const targetNote = initial === "tasks" || initial === "mine" ? params.get("note")?.slice(0, 36) : null;
  const linked =
    stockFromLink(params) === symbol ? horizons.find((h) => h === params.get("cycle")) : undefined;
  const panelKey = ["research", symbol, focus, targetNote, trail, linked ? "linked" : ""].join("/");
  const [stream, toggle] = useSheetField<"events" | "intel" | "decisions">(
    panelKey + "/stream",
    trail ? "decisions" : "events"
  );
  const { prefs, change } = useResearchPreferences();
  const [chosen, setPeriod] = useSheetField<ResearchHorizon | undefined>(panelKey + "/period", undefined);
  const period = linked ?? chosen ?? prefs?.horizon ?? "general";
  const choosePeriod = (h: ResearchHorizon) => {
    if (linked) {
      if (linked !== h) setFilters({ cycle: h });
    } else setPeriod(h);
  };
  const view = initial;
  function setView(next: Mode) {
    setPane("notes");
    if (next !== view) setFilters({ tab: next, note: null, symbol });
  }
  const [busy, setBusy] = useState(false);
  const [pane, setPane] = useSheetField<"evidence" | "notes">(
    panelKey + "/pane",
    initial === "compose" || focus || trail ? "evidence" : "notes"
  );
  const { element: notesRef } = useScrollPlace(panelKey + "/" + view);
  const token = useAuthStore((s) => s.accessToken);
  const userId = useAuthStore((s) => s.authUser?.user_id);
  const inPool = useTerminalStore((s) => s.researchPool.find((p) => p.symbol === symbol));
  const full = useTerminalStore((s) => s.openFullWatch);
  const go = useTerminalStore((s) => s.setActiveView);
  const push = useTerminalStore((s) => s.pushToast);
  const gate = useGuestAuthGate();
  const { data, busy: loading, failed, reload } = useChartQuote(symbol, "day", "1y");
  const evidence = quoteEvidence(data);
  const study = useStudy();
  function start(challenge: boolean) {
    const draft = useResearchDrafts.getState().bySymbol[draftKey(symbol, period)];
    const question = challenge
      ? "请检验当前逻辑并列出可核对的失效条件，区分事实和推测。"
      : "从行业、资金、事件和价格梳理逻辑，列出时间、信息来源和资料缺口。";
    const back = new URLSearchParams(latestResearch(params, symbol).split("?")[1]);
    back.set("tab", initial);
    if (sourceDay && params.get("observed") === sourceDay) back.set("observed", sourceDay);
    if (linked) back.set("cycle", linked);
    for (const key of ["bookScope", "bookPeriod"]) {
      const value = params.get(key);
      if (value && /^(all|this|short|trend|general)$/.test(value)) back.set(key, value);
    }
    if (trail) back.set("decisions", "1");
    if (targetNote) back.set("note", targetNote);
    if (focus) back.set("event", focus.slice(0, 120));
    study({
      symbols: [symbol],
      focus: symbol,
      question,
      challenge,
      intent: challenge ? "standard" : "deep",
      period: "日线",
      source: "个股研究 · " + periods[period],
      adjustment: data?.adj_applied ? "前复权" : "未复权",
      ...challengeBackground(
        challenge && draft ? { ...draft, deadline: draft.deadline || null } : {},
        sourceEvidence,
        evidence
      ),
      returnTo: "/research?" + back,
    });
  }
  const ask = (question: string) => {
    if (!token) {
      gate("登录后可以向副驾驶提问");
      return;
    }
    full(symbol, {
      rightTab: "copilot",
      question: (question + (evidence ? "。引用依据：" + evidence : "。日线资料暂缺，请说明限制。")).slice(
        0,
        400
      ),
    });
  };

  function add(event: ResearchEvent) {
    if (!token) return gate("登录后可以引用到个人研究档案");
    if (symbol !== event.symbol) return;
    const drafts = useResearchDrafts.getState();
    const key = draftKey(symbol, period);
    const list = drafts.bySymbol[key]?.sources ?? [];
    if (list.some((s) => s.id === event.id)) return push({ title: "这条来源已经在草稿中", tone: "info" });
    if (list.length >= 12) return push({ title: "每份档案最多引用 12 条来源", tone: "warn" });
    choosePeriod(period);
    drafts.update(key, { sources: [...list, event] });
    setPane("notes");
    setView("compose");
    push({ title: "已引用到" + periods[period] + "草稿", tone: "success" });
  }

  async function addPlan() {
    if (!token) {
      gate("登录后可以保存交易计划");
      return;
    }
    if (inPool) {
      router.push("/trade?" + new URLSearchParams({ tab: "plans", focusPlan: "pool:" + inPool.pool_id }));
      return;
    }
    setBusy(true);
    try {
      const latest = researchBar(data)?.iso.slice(0, 10);
      const source = selection?.source;
      const title =
        source === "theme"
          ? "板块研究"
          : source === "screener"
            ? "选股雷达"
            : source === "today"
              ? "今日总览"
              : "个股研究";
      const pool = await api.addResearchPool(token, [symbol], title, {
        selection: selection ?? (latest ? { source: "research", day: latest } : undefined),
      });
      if (useAuthStore.getState().authUser?.user_id !== userId) return;
      useTerminalStore.getState().setResearchPool(pool);
      if (!pool.some((item) => item.symbol === symbol)) throw new Error();
      push({ title: "已加入交易计划，等待人工核验", tone: "success" });
    } catch (err) {
      if (userId === useAuthStore.getState().authUser?.user_id) {
        push({ title: err instanceof ApiError ? err.message : "暂时无法加入计划，请稍后重试", tone: "warn" });
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div data-research-symbols={symbol} className="pgc-workspace-frame flex min-h-0 flex-col bg-panel lg:h-full">
      <header className="flex h-9 shrink-0 items-center gap-1 overflow-x-auto whitespace-nowrap border-b border-hairline bg-rail/70 px-2.5 [scrollbar-width:none]">
        <button className="desk-button" onClick={() => full(symbol, { layoutMode: "single" })}>
          <ArrowLeft size={14} />
          看盘
        </button>
        <button
          className="desk-button"
          title="搜索标的"
          onClick={() => useTerminalStore.getState().setCommandPaletteOpen(true)}
        >
          <Search size={14} />
          <span className="font-mono-num">{symbol.split(".")[0]}</span>
        </button>
        <button className="desk-button" onClick={() => go("agent")}>
          <BookOpenText size={14} />
          投研简报
        </button>
        <div className="flex-1" />
        <button
          className="inline-flex shrink-0 items-center gap-1 rounded-[5px] border border-optic/40 bg-optic/[0.12] px-2.5 py-1 text-xs font-semibold text-optic hover:bg-optic/20 disabled:opacity-50"
          disabled={busy || (!inPool && !evidence)}
          onClick={() => void addPlan()}
        >
          {inPool ? "查看交易计划" : "加入交易计划"}
          <ChevronRight size={14} />
        </button>
      </header>
      <div className="flex gap-1 bg-app p-1 lg:hidden">
        <button
          className="desk-button flex-1"
          aria-pressed={pane === "evidence"}
          onClick={() => setPane("evidence")}
        >
          个股证据
        </button>
        <button
          className="desk-button flex-1"
          aria-pressed={pane === "notes"}
          onClick={() => setPane("notes")}
        >
          档案与跟踪
        </button>
      </div>
      <div data-research-grid className="grid min-h-0 flex-1 gap-2 overflow-visible lg:grid-cols-[minmax(0,1.45fr)_minmax(420px,1fr)] lg:overflow-hidden lg:bg-app">
        <section
          data-research-pane
          className={`min-h-0 min-w-0 flex-col rounded-[var(--desk-round)] border border-hairline bg-panel lg:flex ${pane === "evidence" ? "flex" : "hidden"}`}
        >
          <div className="shrink-0 px-2.5 pb-1 pt-2 sm:px-4">
            {stream === "decisions" ? (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <strong>{data?.name || symbol}</strong>
                {data?.name && <span className="font-mono-num text-xs text-ink2">{symbol}</span>}
                {sourceHref && (
                  <Link className="desk-button !text-optic" href={sourceHref}>
                    <ArrowLeft size={13} />
                    返回来源
                  </Link>
                )}
                <button
                  className="desk-button ml-auto !text-optic"
                  onClick={() => {
                    setView("compose");
                    setPane("notes");
                  }}
                >
                  记录判断
                </button>
              </div>
            ) : (
              <>
                {sourceEvidence && (
                  <div className="mb-3 flex flex-wrap items-center gap-2 rounded-[5px] bg-subtle px-3 py-2 text-xs">
                    <span className="font-medium text-optic">带入线索</span>
                    <p className="min-w-0 flex-1 basis-44 break-words leading-5">{sourceEvidence}</p>
                    {selection?.compared?.length && (
                      <span className="text-ink2">同板块 {selection.compared.length} 股对比</span>
                    )}
                    {sourceDay && data && data?.bars.at(-1)?.iso.slice(0, 10) !== sourceDay && (
                      <>
                        <span className="text-gold">保留当日依据，计划按最新资料核对</span>
                        <Link
                          className="desk-button !text-gold"
                          href={
                            sourceHref
                              ? latestResearch(params, symbol) + "&cutoff=1"
                              : "/research?symbol=" +
                                encodeURIComponent(symbol) +
                                "&day=" +
                                sourceDay +
                                "&cutoff=1"
                          }
                        >
                          核对来源日
                        </Link>
                      </>
                    )}
                    {sourceHref && (
                      <Link href={sourceHref} className="desk-button !text-optic">
                        <ArrowLeft size={13} />
                        返回来源
                      </Link>
                    )}
                  </div>
                )}
                {loading && !data && <p className="py-6 text-xs text-ink2">正在读取日线记录…</p>}
                {data && <Evidence data={data} />}
                {(failed || (!loading && !data?.bars.length)) && (
                  <button className="desk-button" onClick={() => reload.current()}>
                    <RefreshCw size={14} />
                    行情暂缺，重新加载
                  </button>
                )}
                <div className="flex flex-wrap gap-1.5">
                  <Link
                    className="desk-button replay-entry"
                    href={"/replay?focus=" + encodeURIComponent(symbol)}
                  >
                    强弱回放
                  </Link>
                  <button className="desk-button bg-optic/10 !text-optic" onClick={() => start(false)}>
                    深入研究
                  </button>
                  <button className="desk-button bg-subtle" onClick={() => start(true)}>
                    挑战判断
                  </button>
                  <button
                    className="desk-button bg-subtle"
                    onClick={() => {
                      setView("compose");
                      setPane("notes");
                    }}
                  >
                    记录判断
                  </button>
                </div>
              </>
            )}
          </div>
          <div role="group" aria-label="个股研究内容" className={tabRow}>
            <button className={tabButton} aria-pressed={stream === "events"} onClick={() => toggle("events")}>
              事件与价格
            </button>
            <button className={tabButton} aria-pressed={stream === "intel"} onClick={() => toggle("intel")}>
              情报与资金
            </button>
            <button
              className={tabButton}
              aria-pressed={stream === "decisions"}
              onClick={() => toggle("decisions")}
            >
              决策记录
            </button>
          </div>
          {stream === "decisions" ? (
            <DecisionLog symbol={symbol} />
          ) : stream === "events" ? (
            <EventLane key={symbol} name={data?.name || symbol} symbol={symbol} add={add} focus={focus} />
          ) : (
            <StockIntelTab key={symbol} onAskIntelDiagnose={ask} />
          )}
        </section>
        <section
          data-research-pane
          className={`min-h-0 min-w-0 flex-col rounded-[var(--desk-round)] border border-hairline bg-panel lg:flex ${pane === "notes" ? "flex" : "hidden"}`}
        >
          <div className={tabRow}>
            {TABS.map(([key, label, Icon]) => (
              <button
                key={key}
                className={tabButton + " grow"}
                aria-pressed={view === key}
                onClick={() => setView(key)}
              >
                <Icon size={14} className="hidden xl:block" />
                {label}
              </button>
            ))}
          </div>
          <div ref={notesRef} className="min-h-0 flex-1 overflow-y-auto p-4 lg:p-5">
            <Notebook
              key={(userId ?? "guest") + (targetNote ?? "")}
              view={view}
              onView={setView}
              period={period}
              choosePeriod={choosePeriod}
              common={prefs?.horizon}
              makeCommon={prefs && !change.isPending ? () => change.mutate({ horizon: period }) : undefined}
              symbol={symbol}
              evidence={evidence}
              sourceEvidence={sourceEvidence}
            />
          </div>
        </section>
      </div>
    </div>
  );
}
