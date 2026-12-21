"use client";

import { EmptyState } from "@/components/shared/EmptyState";
import { PanelHeader } from "@/components/shared/PanelHeader";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Plus } from "lucide-react";
import { amount, disciplineLabels, mistakeLabels, type Fill, type Journal } from "@/components/trade/journal";
import { request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const ledger = "/trade?tab=fills";
const guestHint = "登录后核对当日成交";
const linked = (f: Fill) => Boolean(f.plan || f.plan_snapshot);

export function ReviewDayFillsCard({ tradeDate }: { tradeDate: string }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch || s.hideSymbols);
  if (hidden) return null;
  if (!owner || !token) return (
    <div className="panel-card">
      <EmptyState title={guestHint} action={
        <button type="button" className="desk-button !text-optic" onClick={() => useTerminalStore.getState().openGuestAuthGate(guestHint)}>
          登录
        </button>
      } />
    </div>
  );
  return <MemberDayFills tradeDate={tradeDate} owner={owner} token={token} />;
}

function MemberDayFills({ tradeDate, owner, token }: { tradeDate: string; owner: string; token: string }) {
  const journal = useQuery({
    queryKey: ["trade-journal", owner, "actual"],
    queryFn: ({ signal }) => request<Journal>("/user/trades?account=actual", { token, signal }),
    staleTime: 15_000,
    retry: false,
  });
  const fills = (journal.data?.fills ?? []).filter((f) => f.at.slice(0, 10) === tradeDate);
  const total = fills.length;
  const planned = fills.filter(linked).length;
  const unplanned = total - planned;
  const followed = fills.filter((f) => f.discipline === "planned").length;
  const deviated = fills.filter((f) => f.discipline === "adapted" || f.discipline === "unplanned" || f.mistake).length;
  const reviewed = fills.filter((f) => f.discipline || f.note?.trim() || f.mistake).length;
  const metrics = [
    ["实盘成交", total + " 笔"],
    ["关联计划", planned + "/" + total],
    ["按计划 / 偏离", followed + " / " + deviated],
    ["已写复盘", reviewed + "/" + total],
  ];
  function check(symbol: string) {
    const st = useTerminalStore.getState();
    if (st.privacyMode || st.hideResearch || st.hideSymbols || useAuthStore.getState().accessToken !== token) return;
    // Restore the parked chart first. Off the watch page selectStock opens a preview.
    st.setActiveView("watch");
    st.setChartLayoutMode("single");
    st.selectStock(symbol, true);
    useTerminalStore.setState({
      klinePeriod: "day", klineRange: "all", klineAdjustMode: "none", showRiskSandbox: false,
      chartPlan: "fill:" + tradeDate + ":" + symbol, chartAlertVersion: null,
    });
  }
  const addFill = (
    <button type="button" className="desk-button gap-1 !text-optic" onClick={() => useTerminalStore.getState().setQuickFillOpen(true)}>
      <Plus size={13} />速记补录
    </button>
  );
  const empty = !journal.isPending && !journal.isError && journal.data.account === "actual" && !total;
  return (
    <section aria-label="当日成交与计划执行" className="panel-card min-w-0 break-words px-3 pb-3 text-xs text-ink2">
      <div className="-mx-3">
        <PanelHeader title="当日实盘执行速览" badge={<time>{tradeDate}</time>} actions={
          <>
            {!empty && addFill}
            <Link href={ledger} className="inline-flex items-center gap-1 text-optic hover:underline">
              完整账本复盘 <ArrowUpRight size={13} />
            </Link>
          </>
        } />
      </div>
      {journal.isPending ? <p role="status" className="mt-3">正在核对实盘成交…</p>
        : journal.isError || journal.data.account !== "actual" ? (
          <button type="button" className="mt-3 text-gold" onClick={() => void journal.refetch()}>
            暂时无法读取实盘成交，点击重试
          </button>
        ) : !total ? (
          <EmptyState title="暂无已记录实盘成交" action={addFill} />
        ) : (
          <>
            <dl className="grid grid-cols-2 gap-2 border-b border-hairline py-2 sm:grid-cols-4">
              {metrics.map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd className="font-mono-num mt-1 text-sm font-semibold tabular-nums text-ink1">
                    {value}
                    {label === "关联计划" && unplanned > 0 && (
                      <span className="block text-[11px] text-gold">计划外 {unplanned}</span>
                    )}
                  </dd>
                </div>
              ))}
            </dl>
            <ul className="divide-y divide-hairline">
              {fills.slice(0, 6).map((f) => (
                <li key={(f.book_id || "main") + ":" + f.seq} className="flex flex-wrap items-center gap-x-2 gap-y-1.5 py-2">
                  <time>{f.at.slice(11, 16)}</time>
                  <strong className="text-ink1">{f.name}</strong>
                  <span className="font-mono-num">{f.symbol.split(".")[0]}</span>
                  <span className={f.side === "buy" ? "rounded-subtle bg-up/10 px-1 text-up" : "rounded-subtle bg-down/10 px-1 text-down"}>
                    {f.side === "buy" ? "买入" : "卖出"}
                  </span>
                  <span className="font-mono-num tabular-nums text-ink1">
                    {amount(f.price, false, Math.round(f.price * 100) / 100 === f.price ? 2 : 4)} × {amount(f.quantity, false, 0)} 股
                  </span>
                  <span className={linked(f) ? "rounded-subtle bg-optic/10 px-1 text-optic" : "rounded-subtle bg-gold/10 px-1 text-gold"}>
                    {linked(f) ? "关联计划" : "计划外"}
                  </span>
                  {f.discipline && <span>{disciplineLabels[f.discipline]}</span>}
                  {f.mistake && <span className="text-gold">{mistakeLabels[f.mistake]}</span>}
                  <button type="button" className="ml-auto text-optic hover:underline" onClick={() => check(f.symbol)}>
                    看图核对
                  </button>
                </li>
              ))}
            </ul>
            {total > 6 && (
              <Link href={ledger} className="font-mono-num mt-2 inline-flex items-center gap-1 text-optic">
                查看全部 {total} 笔 <ArrowUpRight size={13} />
              </Link>
            )}
          </>
        )}
    </section>
  );
}
