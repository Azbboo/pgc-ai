"use client";

import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { Suspense, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { PersonalUsLedger } from "@/components/us/PersonalUsLedger";
import { ArrowRight, RefreshCw } from "lucide-react";
import { useUsDay } from "@/components/us/useUsDay";
import { daysToExpiry, expiryText } from "@/components/us/usSession";
import { settlement, strategyGroup } from "@/components/us/usLedgerEvidence";
import { UsLedgerPrivacy } from "@/components/us/UsLedgerPrivacy";
import { OptionTermTooltip } from "@/components/us/OptionTermTooltip";
import { summarizeUsLedger, usLedgerDate } from "@/components/us/usReview";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { fmtPct } from "@/lib/formatters";
import { usApi } from "@/lib/usApi";
import { fmtSignedUsd, fmtUsd } from "@/lib/usOptionsHelpers";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

function pnlTone(value?: number | null) {
  return value && Number.isFinite(value) ? (value > 0 ? "text-up" : "text-down") : "text-ink1";
}

export default function UsReviewPage() {
  return (
    <Suspense fallback={<WorkspaceRouteSkeleton variant="ledger" label="正在载入美股复盘" />}>
      <UsReviewContent />
    </Suspense>
  );
}

function UsReviewContent() {
  const hidden = useTerminalStore((s) => s.privacyMode);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const params = useSearchParams();
  const actual = params.get("account") === "actual";
  const raw = params.get("symbol") || "";
  const symbol = /^[A-Z][A-Z0-9.-]{0,15}$/.test(raw) ? raw : "";
  if (hidden) return <UsLedgerPrivacy />;
  const tabs = (
    <nav className="inline-flex divide-x divide-hairline overflow-hidden rounded-[4px] border border-hairline bg-rail text-xs" aria-label="美股账本">
      {["模拟复盘", "个人成交"].map((label, i) => (
        <Link
          key={label}
          href={i ? "/us/review?account=actual" : "/us/review"}
          aria-current={actual === !!i ? "page" : undefined}
          className={
            "inline-flex h-7 items-center px-2 " +
            (actual === !!i ? "bg-panel font-semibold text-optic" : "text-ink2 hover:text-ink1")
          }
        >
          {label}
        </Link>
      ))}
    </nav>
  );
  return actual ? (
    <PersonalUsLedger key={owner + ":" + params.toString()} tabs={tabs} symbol={symbol} />
  ) : (
    <VisibleReview key={owner} tabs={tabs} />
  );
}

function VisibleReview({ tabs }: { tabs: React.ReactNode }) {
  const token = useAuthStore((s) => s.accessToken);
  const user = useAuthStore((s) => s.authUser?.user_id);
  const selectSymbol = useTerminalStore((s) => s.setUsSelectedSymbol);
  const open = useTerminalStore((s) => s.setActiveView);
  const gate = useGuestAuthGate();
  const today = useUsDay();
  const [combination, setCombination] = useState("");
  const [filter, setFilter] = useState("");
  const [date, setDate] = useState("");
  const [status, setStatus] = useState("");
  const ledger = useQuery({
    queryKey: ["us", "review", user],
    queryFn: () => usApi.listPositions(token),
    enabled: Boolean(user && token),
    gcTime: 0,
    retry: false,
  });
  const rows = useMemo(
    () =>
      ledger.data?.positions
        ?.filter((s) => s.user_id === user)
        .map((row) => ({
          ...row,
          day: usLedgerDate(row.status === "CLOSED" ? row.closed_at : row.opened_at),
        }))
        .sort((a, b) => b.day.localeCompare(a.day)) ?? [],
    [ledger.data, user]
  );
  const dates = Array.from(new Set(rows.map((row) => row.day).filter(Boolean)));
  const symbols = Array.from(new Set(rows.map((row) => row.underlying))).sort();
  const groups = useMemo(() => {
    const map = new Map<string, typeof rows>();
    for (const row of rows) {
      const key = strategyGroup(row);
      if (!map.has(key)) map.set(key, []);
      map.get(key)?.push(row);
    }
    return map;
  }, [rows]);
  const group = groups.get(combination);
  const filtered =
    group ??
    rows.filter(
      (row) =>
        (!filter || row.underlying === filter) &&
        (!date || row.day === date) &&
        (!status || row.status === status)
    );
  const summary = summarizeUsLedger(filtered);
  const control = "font-mono-num h-8 rounded-md border border-hairline bg-subtle px-2 text-xs";
  const reset = () => {
    setCombination("");
    setDate("");
    setFilter("");
    setStatus("");
  };

  return (
    <section className="pgc-workspace-frame mx-auto min-h-full max-w-[1600px] border border-hairline bg-panel text-xs">
      <header className="flex flex-wrap items-center gap-2 border-b border-hairline px-3 py-1.5">
        {tabs}
        <h1 className="sr-only">美股复盘</h1>
        <span className="text-gold max-sm:hidden">期权模拟账本</span>
        <button
          type="button"
          onClick={() => open("us_lab")}
          className="ml-auto inline-flex h-8 items-center gap-1 rounded-md bg-optic/10 px-3 text-optic hover:bg-optic/20"
        >
          前往策略沙盘 <ArrowRight size={14} />
        </button>
      </header>
      {!token || !user ? (
        <div className="mx-auto flex min-h-[42dvh] max-w-sm flex-col items-center justify-center gap-3 p-6 text-center">
          <h2 className="text-base font-medium">登录后查看个人模拟记录</h2>
          <p className="leading-5 text-ink2">
            按美东日期、标的和持仓状态复查合约，核对已平仓盈亏与复盘笔记。
          </p>
          <button
            type="button"
            onClick={() => gate("登录后查看你的模拟持仓与平仓记录")}
            className="h-9 rounded-md bg-optic/15 px-6 text-sm text-optic"
          >
            登录
          </button>
        </div>
      ) : (
        <>
          {group ? (
            <div className="mx-4 flex flex-wrap items-center justify-between gap-3 rounded-md border border-hairline bg-rail/60 px-3 py-2">
              <b className="font-mono-num">
                {group[0].underlying} · 同组 {group.length} 腿 · 开仓于美东 {usLedgerDate(group[0].opened_at)}
              </b>
              <button
                type="button"
                onClick={() => setCombination("")}
                className="rounded-md bg-optic/10 px-3 py-1.5 text-optic"
              >
                返回筛选结果
              </button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2 px-4 py-2">
              <select
                aria-label="美东日期"
                className={control}
                value={date}
                onChange={(e) => setDate(e.target.value)}
              >
                <option value="">全部日期 · 美东</option>
                {dates.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
              <select
                aria-label="复盘标的"
                className={control}
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                <option value="">全部标的</option>
                {symbols.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
              <select
                aria-label="持仓状态"
                className={control}
                value={status}
                onChange={(e) => setStatus(e.target.value)}
              >
                <option value="">全部状态</option>
                <option value="OPEN">持仓中</option>
                <option value="CLOSED">已平仓</option>
              </select>
              {(filter || date || status) && (
                <button type="button" onClick={reset} className="h-8 px-1 text-optic">
                  重置
                </button>
              )}
              <button
                type="button"
                onClick={() => void ledger.refetch()}
                disabled={ledger.isFetching}
                className="ml-auto inline-flex h-8 items-center gap-1 text-ink2 hover:text-optic"
              >
                <RefreshCw size={14} className={ledger.isFetching ? "animate-spin" : ""} />
                刷新
              </button>
            </div>
          )}
          {ledger.isPending ? (
            <p className="p-8 text-center text-ink2">正在读取模拟账本…</p>
          ) : ledger.isError ? (
            <p role="status" className="p-8 text-center text-gold">
              账本暂时无法读取，请稍后刷新。
            </p>
          ) : !filtered.length ? (
            <div className="p-8 text-center text-ink2">
              {rows.length
                ? "当前筛选没有记录，可重置条件。"
                : "还没有模拟记录。可在策略沙盘中建立组合并记入模拟账本。"}
            </div>
          ) : (
            <>
              <dl className="font-mono-num mx-4 mt-2 grid grid-cols-2 gap-4 rounded-md border border-hairline bg-rail/60 p-4 text-ink2 sm:grid-cols-4">
                <div>
                  <dt>已实现盈亏 · 美元</dt>
                  <dd className={`mt-1 text-lg font-semibold ${pnlTone(summary.realized)}`}>
                    {fmtSignedUsd(summary.realized)}
                  </dd>
                </div>
                <div>
                  <dt>盈利合约占比</dt>
                  <dd className="mt-1 text-lg text-ink1">{fmtPct(summary.winPct, 1, false)}</dd>
                </div>
                <div>
                  <dt>已平仓 · 腿</dt>
                  <dd className="mt-1 text-lg text-ink1">{summary.closed}</dd>
                </div>
                <div>
                  <dt>持仓中 · 腿</dt>
                  <dd className="mt-1 text-lg text-ink1">{summary.held}</dd>
                </div>
              </dl>
              <p className="px-4 py-3 leading-5 text-ink2">
                {group
                  ? "已展开同组全部合约，暂不应用日期与状态筛选。"
                  : "已平仓按平仓日、持仓中按开仓日筛选。"}
                仅统计已结算且有盈亏的 {summary.measured} 条合约腿，不计浮盈亏。
              </p>
              <div className="max-h-[64dvh] overflow-auto">
                <table className="w-full whitespace-nowrap text-right max-md:block">
                  <thead className="sticky top-0 bg-subtle text-ink2 max-md:sr-only">
                    <tr>
                      {[
                        "标的与组合",
                        "美东日期",
                        "状态",
                        "到期日",
                        "合约",
                        "数量",
                        "开仓",
                        "平仓",
                        "已实现盈亏",
                        "复盘笔记",
                      ].map((s) => (
                        <th
                          key={s}
                          className="px-3 py-2 text-[11px] font-medium first:text-left last:text-left"
                        >
                          {s}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="font-mono-num md:divide-y md:divide-hairline max-md:block max-md:space-y-2 max-md:px-4">
                    {filtered.map((row) => {
                      const days = daysToExpiry(row.expiration, today);
                      const expired = days == null || days < 0;
                      const size = groups.get(strategyGroup(row))?.length ?? 1;
                      const proof =
                        row.status === "CLOSED" ? settlement(row, row.close_price ?? row.exit_price) : null;
                      return (
                        <tr
                          key={row.position_id}
                          className="md:hover:bg-subtle max-md:grid max-md:grid-cols-2 max-md:items-center max-md:gap-y-2 max-md:rounded-md max-md:border max-md:border-hairline max-md:bg-rail/60 max-md:py-3 max-md:[&>td:nth-child(odd)]:text-left"
                        >
                          <td className="px-3 md:py-3 text-left">
                            <button
                              type="button"
                              className="font-semibold text-optic"
                              title="查看该标的期权链"
                              onClick={() => {
                                selectSymbol(row.underlying);
                                const store = useTerminalStore.getState();
                                store.setUsCycleFilter("ALL");
                                store.setUsSelectedContract(null);
                                store.setUsSelectedExpiration(expired ? null : row.expiration);
                                open("us_options");
                              }}
                            >
                              {row.underlying}
                            </button>
                            {size > 1 && !group && (
                              <button
                                type="button"
                                className="ml-2 rounded-md bg-subtle px-2 py-1 text-ink2 hover:text-optic"
                                onClick={() => setCombination(strategyGroup(row))}
                              >
                                同组 {size} 腿
                              </button>
                            )}
                          </td>
                          <td className="px-3">
                            <span className="text-ink2 md:hidden">美东 </span>
                            {row.day || "—"}
                          </td>
                          <td className="px-3">
                            {row.status === "CLOSED" ? "已平仓" : expired ? "待结算" : "持仓中"}
                          </td>
                          <td className="px-3">
                            <span className="text-ink2 md:hidden">到期 </span>
                            {row.expiration}
                            {row.status !== "CLOSED" && (
                              <small className="block text-gold">{expiryText(row.expiration, today)}</small>
                            )}
                          </td>
                          <td className="px-3">
                            {row.side === "BUY" ? "买入" : "卖出"} {row.strike}{" "}
                            <OptionTermTooltip term={row.option_type === "call" ? "Call" : "Put"} />
                          </td>
                          <td className="px-3">
                            {row.contracts}
                            <span className="md:hidden"> 张</span>
                          </td>
                          <td className="px-3">
                            <span className="text-ink2 md:hidden">开仓 </span>
                            {fmtUsd(row.entry_price)}
                          </td>
                          <td className="px-3">
                            <span className="text-ink2 md:hidden">平仓 </span>
                            {fmtUsd(row.close_price ?? row.exit_price)}
                          </td>
                          <td className={`col-span-2 px-3 ${pnlTone(row.realized_pnl)}`}>
                            <span className="text-ink2 md:hidden">已实现盈亏 </span>
                            {row.status === "CLOSED" && row.realized_pnl != null
                              ? fmtSignedUsd(row.realized_pnl)
                              : "—"}
                            {proof && <small className="block text-ink2">{proof.formula}</small>}
                          </td>
                          <td className="col-span-2 min-w-[180px] max-w-xs whitespace-normal break-words px-3 text-left text-ink2 md:py-3">
                            {row.entry_note && <p>开仓依据 · {row.entry_note}</p>}
                            {row.review_note && row.review_note !== row.entry_note && (
                              <p className="text-ink1">复盘 · {row.review_note}</p>
                            )}
                            {!row.entry_note && !row.review_note && "—"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}
