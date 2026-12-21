"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, EyeOff, Plus, RefreshCw, Search } from "lucide-react";
import { request } from "@/lib/httpClient";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { useSearchParams } from "next/navigation";
import { initialBook } from "@/components/trade/capital";
import { BookControl } from "@/components/trade/BookControl";
import { amount, changeTone } from "@/components/trade/journal";
import { ExecutionDialog } from "./ExecutionDialog";
import { ExecutionDetail } from "./ExecutionDetail";
import {
  bookResult,
  postedResult,
  viewGroups,
  stateLabels,
  type Draft,
  type Journal,
} from "./personalExecution";
import css from "@/components/trade/TradeDesk.module.css";

export function PersonalUsLedger({ tabs, symbol }: { tabs: React.ReactNode; symbol: string }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const gate = useGuestAuthGate();
  const params = useSearchParams();
  const [book, setBook] = useState(() => initialBook(params.get("book")));
  if (!owner || !token || owner === "user-demo-trader")
    return (
      <section className="pgc-workspace-frame bg-panel p-4 text-xs">
        {tabs}
        <div className="mx-auto flex min-h-[40dvh] max-w-sm flex-col items-center justify-center gap-3 px-4 text-center">
          <p>登录后记录正股、期权和组合成交，核对到期结果与盈亏归因。</p>
          <button className={css.secondary} onClick={() => gate("登录后查看个人美元账本")}>
            登录
          </button>
        </div>
      </section>
    );
  return <Books key={owner + book} {...{ owner, token, book, select: setBook, tabs, symbol }} />;
}

function Books({
  owner,
  token,
  book,
  select,
  tabs,
  symbol,
}: {
  owner: string;
  token: string;
  book: string;
  select: (id: string) => void;
  tabs: React.ReactNode;
  symbol: string;
}) {
  const toggle = useTerminalStore((s) => s.togglePrivacyMode);
  const query = useQuery({
    queryKey: ["us-trades", owner, book],
    staleTime: 10_000,
    retry: false,
    queryFn: ({ signal }) => request<Journal>("/user/us-trades?book_id=" + book, { token, signal }),
  });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [filter, setFilter] = useState(symbol);
  const [status, setStatus] = useState("");
  const [date, setDate] = useState("");
  const [group, setGroup] = useState(0);
  const data = query.data;
  const rows = viewGroups(data?.groups ?? [], filter, status, date);
  const active = rows.find((g) => g.group === group) ?? rows[0];
  const detail = !!group && active?.group === group;
  function reset() {
    setFilter("");
    setStatus("");
    setDate("");
    setGroup(0);
  }
  function close(focus?: number) {
    setDraft(null);
    if (focus) {
      reset();
      setGroup(focus);
    }
  }
  const record = () => setDraft({ kind: "open", symbol });
  const control = "font-mono-num h-8 min-w-0 max-w-full rounded-subtle border border-hairline bg-rail px-2 text-xs text-ink1";
  return (
    <section className="pgc-workspace-frame flex min-h-full w-full flex-col gap-[var(--desk-gap)] bg-app text-xs lg:h-full">
      <header className="flex shrink-0 flex-wrap items-center gap-2 rounded-subtle border border-hairline bg-panel px-3 py-2">
        {tabs}
        <BookControl owner={owner} token={token} market="US" value={book} onChange={select} />
        <span className="hidden text-ink2 md:block">美元 · 美东时间</span>
        <button className="desk-button ml-auto" aria-label="隐藏交易信息" onClick={toggle}>
          <EyeOff size={15} />
        </button>
        <button
          className="desk-button"
          aria-label="刷新美元账本"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          <RefreshCw size={15} className={query.isFetching ? "animate-spin" : ""} />
        </button>
        <button
          disabled={!data || query.isError}
          onClick={record}
          className={css.primary + " !min-h-8 !flex-none disabled:opacity-50"}
        >
          <Plus size={14} />
          记录开仓
        </button>
      </header>
      {query.isError ? (
        <p role="alert" className="p-4 text-gold">
          个人成交读取失败，请刷新账本核对。
        </p>
      ) : !data ? (
        <p className="p-4 text-ink2">正在读取个人成交…</p>
      ) : (
        <>
          <div className="grid min-h-0 min-w-0 flex-1 gap-[var(--desk-gap)] md:grid-cols-[clamp(300px,30%,420px)_minmax(0,1fr)]">
            <aside
              className={
                (detail ? "hidden md:flex" : "flex") +
                " min-h-0 min-w-0 flex-col gap-3 rounded-subtle border border-hairline bg-panel p-3 md:p-4"
              }
            >
              <dl className="grid grid-cols-2 gap-3 [&_dd]:break-all [&_dd]:font-mono-num [&_dd]:text-lg [&_dt]:text-ink2">
                <div>
                  <dt>累计已实现 · 美元</dt>
                  <dd className={changeTone(data.realized)}>{amount(bookResult(data))}</dd>
                </div>
                <div>
                  <dt>浮动盈亏 · 美元</dt>
                  <dd className={changeTone(data.unrealized)}>
                    {amount(data.open_count ? data.unrealized : null)}
                  </dd>
                </div>
              </dl>
              <div className="flex flex-wrap items-center justify-between gap-x-2 text-ink2">
                <span>
                  全组合估值覆盖{" "}
                  <span className="font-mono-num">
                    {data.marked_count}/{data.open_count}
                  </span>{" "}
                  腿
                </span>
                {data.settlement_count > 0 && (
                  <button
                    className="text-gold"
                    onClick={() => {
                      reset();
                      setStatus("settlement");
                    }}
                  >
                    {data.settlement_count} 腿待结算 →
                  </button>
                )}
              </div>
              <label className="flex items-center gap-2 rounded-subtle border border-hairline bg-rail px-2 text-ink2 transition-[border-color,box-shadow] focus-within:border-optic focus-within:ring-2 focus-within:ring-optic/15">
                <Search size={14} />
                <input
                  type="search"
                  value={filter}
                  onChange={(e) => {
                    setFilter(e.target.value);
                    setGroup(0);
                  }}
                  className="font-mono-num h-8 min-w-0 max-w-full flex-1 bg-transparent text-xs text-ink1 outline-none"
                  placeholder="搜索标的、合约或交易名称"
                  aria-label="筛选个人成交"
                />
              </label>
              <div className="flex flex-wrap gap-1">
                <PrecisionSelect
                  variant="compact"
                  aria-label="结算状态"
                  value={status}
                  size="md"
                  onChange={(nextValue) => {
                    setStatus(nextValue);
                    setGroup(0);
                  }}
                  options={[["", "全部状态"], ...Object.entries(stateLabels)]}
                />
                <input
                  className={control + " max-w-36"}
                  type="date"
                  title="美东开仓或退出日期"
                  aria-label="美东开仓或退出日期"
                  value={date}
                  onChange={(e) => {
                    setDate(e.target.value);
                    setGroup(0);
                  }}
                />
                {(filter || date || status) && (
                  <button className="ml-auto text-optic" onClick={reset}>
                    重置
                  </button>
                )}
              </div>
              <div className="space-y-1 overflow-y-auto overscroll-contain">
                {rows.map((g) => (
                  <button
                    key={g.group}
                    aria-pressed={active === g}
                    onClick={() => setGroup(g.group)}
                    className="flex w-full items-center gap-2 border-b border-hairline px-3 py-2 text-left hover:bg-subtle aria-pressed:bg-optic/10"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-baseline gap-2">
                        <b className="font-mono-num text-[14px]">{g.symbol}</b>
                        <span className="truncate">{g.strategy}</span>
                      </div>
                      <div className="mt-1 text-ink2">
                        <span className="font-mono-num">
                          {g.at.slice(0, 10)} · {g.legs.length}
                        </span>{" "}
                        腿 · {stateLabels[g.state]}
                      </div>
                    </div>
                    <span className={"font-mono-num break-all " + changeTone(g.realized)}>
                      {amount(postedResult(g))}
                    </span>
                    <ChevronRight size={14} className="text-ink2" />
                  </button>
                ))}
                {!rows.length && (
                  <p className="py-3 text-center text-ink2">
                    {data.groups.length ? "未找到符合条件的记录" : "此组合还没有个人成交"}
                  </p>
                )}
              </div>
              <p className="mt-auto text-[11px] leading-5 text-ink2">
                列表右侧为已实现盈亏。各腿报价时间可能不同步，缺一条就暂不汇总浮盈亏。模拟记录单独保存。
              </p>
            </aside>
            {active ? (
              <div
                key={active.group}
                className={
                  (detail ? "block" : "hidden md:block") +
                  " min-h-0 min-w-0 rounded-subtle border border-hairline bg-panel lg:overflow-y-auto"
                }
              >
                <ExecutionDetail group={active} start={setDraft} back={() => setGroup(0)} />
              </div>
            ) : (
              <div className="flex min-h-44 flex-col items-center justify-center gap-3 rounded-subtle border border-hairline bg-panel p-5 text-center">
                <h2 className="text-sm font-medium">
                  {data.groups.length ? "调整筛选后查看交易" : "从一笔已发生的成交开始"}
                </h2>
                <p className="max-w-xs leading-5 text-ink2">
                  按成交单分别记录股数、合约、费用与开仓判断。这里只记账，不会发送交易指令。
                </p>
                <button className={css.secondary} onClick={data.groups.length ? reset : record}>
                  {data.groups.length ? "查看全部" : "记录第一笔"}
                </button>
              </div>
            )}
          </div>
          {draft && (
            <ExecutionDialog owner={owner} token={token} current={data} draft={draft} close={close} />
          )}
        </>
      )}
    </section>
  );
}
