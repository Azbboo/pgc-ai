"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { performanceQuery } from "@/lib/screenerQueries";
import { FetchingBar } from "@/components/shared/FetchingBar";
import { ArrowUpRight, RefreshCw, X } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { useSheetField } from "@/hooks/useSheetField";
import { api } from "@/lib/api";
import type { SignalActions } from "./SignalInspector";
import { SignalScorecardDeck } from "./SignalScorecardDeck";
import { SignalOutcomeShowcase } from "./SignalOutcomeShowcase";
import css from "./SignalScorecard.module.css";

const outcomes = [
  ["ALL", "全部信号"], ["WIN", "盈利兑现"], ["BIG_MEAT", "大肉 ≥+3%"], ["NOODLE", "大面警示"],
] as const;
const queryPolicy = { retry: 1, staleTime: 30_000, gcTime: 120_000 };

export function SignalLedger({
  switcher,
  day,
  historical,
  riskReady = true,
  riskReason = "",
  blockedSymbols,
  onSelectStock,
  onAddToPlan,
}: SignalActions & {
  day: string;
  switcher: ReactNode;
}) {
  const [days, setDays] = useSheetField("signals/window", 45);
  const [strategy, setStrategy] = useSheetField("signals/focus", "");
  const [outcome, setOutcome] = useSheetField("signals/outcome", "ALL");
  const [date, setDate] = useSheetField("signals/date/" + day + "/" + historical, historical ? day : "");
  const asOf = historical ? day : undefined;
  const performance = useQuery({
    ...performanceQuery(days, asOf),
    ...queryPolicy,
    placeholderData: historical ? undefined : keepPreviousData,
  });
  const history = useQuery({
    ...queryPolicy,
    placeholderData: historical ? undefined : keepPreviousData,
    queryKey: ["signals/history", days, strategy, outcome, ...(asOf ? [asOf] : [])],
    queryFn: () => api.strategyHistory({
      days, as_of: asOf, strategy_id: strategy || "ALL", outcome_filter: outcome, limit: 300,
    }),
  });
  const busy = performance.isFetching || history.isFetching;
  const refresh = () => {
    void performance.refetch();
    void history.refetch();
  };
  const perf = performance.data;
  const log = history.data;

  return (
    <section aria-label="信号复盘" className={"relative " + css.workspace}>
      <FetchingBar active={busy} />
      <div className={"panel-card " + css.toolbar}>
        {switcher}
        <div className={css.group} role="group" aria-label="账单窗口">
          {[20, 45, 60].map((n) => (
            <button className="font-mono-num tabular-nums" key={n} aria-pressed={days === n} onClick={() => setDays(n)}>近{n}日</button>
          ))}
        </div>
        <div className={css.group} role="group" aria-label="按平仓净收益筛选" title="按平仓净收益筛选，大面指平仓净亏至少4%">
          {outcomes.map(([value, label]) => (
            <button key={value} aria-pressed={outcome === value} onClick={() => setOutcome(value)}>{label}</button>
          ))}
        </div>
        {date && (
          <button className={css.reset} onClick={() => setDate("")}>
            <time className="font-mono-num tabular-nums">{date}</time> 查看全窗口 <X size={12} />
          </button>
        )}
        <div className={css.tools}>
          <Link href="/screener?mode=evolution">策略进化台 <ArrowUpRight size={14} /></Link>
          <button aria-label="刷新策略账单" title="刷新策略账单" disabled={busy} onClick={refresh}>
            <RefreshCw size={14} className={busy ? "motion-safe:animate-spin" : ""} />
          </button>
        </div>
      </div>
      {(performance.isError || history.isError) && (
        <p className={css.notice} role="alert">
          {performance.isError && "策略曲线暂时无法更新。"}
          {history.isError && "兑现明细暂时无法更新。"}
          {(performance.isRefetchError || history.isRefetchError) && "保留上次结果。"}
          <button className="desk-button text-optic" onClick={refresh}>重试</button>
        </p>
      )}
      <SignalScorecardDeck performance={perf} summary={log?.summary} strategy={strategy}
        focus={setStrategy} date={date} selectDate={setDate} />
      {history.isPending && <p className={css.notice} role="status">正在核对策略兑现记录…</p>}
      {log && (
        <div className="contents" inert={history.isPlaceholderData}>
          <SignalOutcomeShowcase key={[days, strategy, outcome, date].join("/")}
            items={log.items ?? []} total={log.total} date={date} day={day} historical={historical}
            riskReady={riskReady} riskReason={riskReason} blockedSymbols={blockedSymbols}
            clearDate={() => setDate("")} onSelectStock={onSelectStock} onAddToPlan={onAddToPlan} />
        </div>
      )}
    </section>
  );
}
