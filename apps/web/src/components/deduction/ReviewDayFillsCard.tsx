"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, Plus } from "lucide-react";
import { amount, disciplineLabels, mistakeLabels, type Fill, type Journal } from "@/components/trade/journal";
import { request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const ledger = "/trade?tab=fills";
const guestHint = "登录后可在盘后总览直接核对当日成交与计划执行偏离";
const linked = (f: Fill) => Boolean(f.plan || f.plan_snapshot);

export function ReviewDayFillsCard({ tradeDate }: { tradeDate: string }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch || s.hideSymbols);
  if (hidden) return null;
  if (!owner || !token) return (
    <div className="flex items-center justify-between gap-3 rounded-[var(--desk-round)] border border-hairline bg-panel px-4 py-2 text-xs text-ink2">
      {guestHint}
      <button type="button" className="desk-button shrink-0 !text-optic" onClick={() => useTerminalStore.getState().openGuestAuthGate(guestHint)}>
        登录
      </button>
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
    gcTime: 0,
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
  return (
    <section aria-label="当日成交与计划执行" className="rounded-[var(--desk-round)] border border-hairline bg-panel p-4 text-xs text-ink2">
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="mr-auto text-sm font-bold text-ink1">当日实盘执行速览 · <time>{tradeDate}</time></h3>
        <button type="button" className="desk-button gap-1 !text-optic" onClick={() => useTerminalStore.getState().setQuickFillOpen(true)}>
          <Plus size={13} />速记补录
        </button>
        <Link href={ledger} className="inline-flex items-center gap-1 text-optic hover:underline">
          完整账本复盘 <ArrowUpRight size={13} />
        </Link>
      </header>
      {journal.isPending ? <p role="status" className="mt-3">正在核对实盘成交…</p>
        : journal.isError || journal.data.account !== "actual" ? (
          <button type="button" className="mt-3 text-gold" onClick={() => void journal.refetch()}>
            暂时无法读取实盘成交，点击重试
          </button>
        ) : !total ? (
          <p className="mt-3 leading-5"><time>{tradeDate}</time> 暂无已记录实盘成交 · 可点右上「速记补录」录入或保持空仓纪律</p>
        ) : (
          <>
            <dl className="my-3 grid grid-cols-2 gap-2 rounded-md bg-subtle px-3 py-2 md:grid-cols-4">
              {metrics.map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd className="font-mono-num mt-1 text-sm font-semibold tabular-nums text-ink1">
                    {value}
                    {label === "关联计划" && unplanned > 0 && (
                      <span className="ml-2 text-[11px] text-gold">计划外 {unplanned}</span>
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
                  <span className={f.side === "buy" ? "rounded bg-up/10 px-1 text-up" : "rounded bg-down/10 px-1 text-down"}>
                    {f.side === "buy" ? "买入" : "卖出"}
                  </span>
                  <span className="font-mono-num tabular-nums text-ink1">
                    {amount(f.price, false, Math.round(f.price * 100) / 100 === f.price ? 2 : 4)} × {amount(f.quantity, false, 0)} 股
                  </span>
                  <span className={linked(f) ? "rounded bg-optic/10 px-1 text-optic" : "rounded bg-gold/10 px-1 text-gold"}>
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
