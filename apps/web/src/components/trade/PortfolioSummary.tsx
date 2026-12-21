"use client";

import { InfoTip } from "@/components/shared/InfoTip";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { request } from "@/lib/httpClient";
import { bookTitle, currency, exposureBySymbol, type Summary } from "./capital";
import { amount, changeTone } from "./journal";

function Totals({
  label,
  totals,
}: {
  label: string;
  totals: { cost: number; realized: number; equity: number | null; closing_count: number };
}) {
  return (
    <section className="rounded-subtle bg-rail px-4 py-3">
      <h3 className="mb-2 font-semibold">{label}</h3>
      <dl className="grid grid-cols-3 gap-2 text-ink2">
        <div>
          持仓成本<dd className="break-all font-mono text-ink1">{amount(totals.cost)}</dd>
        </div>
        <div>
          已实现盈亏
          <dd className={"break-all font-mono " + changeTone(totals.realized)}>
            {amount(totals.closing_count ? totals.realized : null)}
          </dd>
        </div>
        <div>
          净资产<dd className="break-all font-mono text-ink1">{amount(totals.equity)}</dd>
        </div>
      </dl>
    </section>
  );
}

export function PortfolioSummary({ owner, token }: { owner: string; token: string }) {
  const query = useQuery({
    queryKey: ["capital-balance", owner],
    retry: false,
    queryFn: ({ signal }) => request<Summary>("/user/capital/summary", { token, signal }),
  });
  const data = query.data;
  if (query.isError)
    return (
      <button className="py-5 text-optic" onClick={() => void query.refetch()}>
        暂时无法汇总，重新读取
      </button>
    );
  if (!data)
    return (
      <p role="status" className="py-5 text-ink2">
        正在核对成交及报价…
      </p>
    );
  const fx = data.exchange;
  return (
    <div className="space-y-3">
      <div className="grid gap-2 md:grid-cols-2">
        {data.currencies.map((c) => (
          <div key={c.currency}>
            <Totals
              label={
                currency[c.currency] +
                " · " +
                c.count +
                " 个组合" +
                (c.equity_day ? " · 净值日 " + c.equity_day : "")
              }
              totals={c}
            />
            <p className="px-2 pt-1 text-ink2">
              已估值 {c.marked_count} / {c.open_count} 仓位
              {c.fees_missing > 0 && " · " + c.fees_missing + " 笔未计费用"}
              {c.cash_income != null && c.cash_income !== 0 && (
                <>
                  {" "}
                  · 分红净额 <span className="font-mono-num">{amount(c.cash_income)}</span> 单列
                </>
              )}
            </p>
          </div>
        ))}
      </div>
      {data.converted && (
        <Totals
          label="折合人民币 · 仅供对照"
          totals={{
            ...data.converted,
            closing_count: data.currencies.reduce((n, c) => n + c.closing_count, 0),
          }}
        />
      )}
      <h3 className="flex items-center gap-1 font-semibold">
        实盘组合
        <InfoTip
          label="汇率与持仓成本口径"
          content={[
            fx
              ? `按 ${fx.as_of} 的汇率折算，1 美元兑 ${fx.cny_per_usd} 元人民币（${fx.source}）。`
              : "未登记汇率，两种币种分别显示。",
            "净值只合并同日记录，折算还需匹配汇率日。期权按权利金绝对值计成本，空头另有履约风险。",
            "仅统计个人实盘记录。美股使用各腿可核对的最新报价，时间可能不同步。市值为绝对值，浮动盈亏按方向计算，缺价时整组留空。",
          ].join("\n")}
        />
      </h3>
      {data.books.map((b) => (
        <details key={b.market + b.book_id} className="group rounded-subtle bg-subtle/60 px-3 py-2">
          <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2">
            <ChevronRight size={14} className="transition-transform group-open:rotate-90" />
            <span className="font-medium">{bookTitle(b)}</span>
            <span className="text-ink2">
              {currency[b.currency]} · 已估值 {b.marked_count}/{b.open_count}
            </span>
            <span className="ml-auto">
              浮动{" "}
              <b className={"font-mono " + changeTone(b.unrealized)}>
                {amount(b.open_count ? b.unrealized : null)}
              </b>
            </span>
          </summary>
          <p className="mt-3 text-ink2">
            已实现{" "}
            <span className={"font-mono " + changeTone(b.realized)}>
              {amount(b.closing_count ? b.realized : null)}
            </span>{" "}
            ·
            {b.equity
              ? " 净资产 " + amount(Number(b.equity)) + "（" + b.equity_day + "）"
              : " 尚未登记净资产"}
          </p>
          {b.cash_income != null && b.cash_income !== 0 && (
            <p className="text-ink2">
              分红与补扣净额 <span className="font-mono-num">{amount(b.cash_income)}</span> 元
            </p>
          )}
          {exposureBySymbol(b.items).map((r) => (
            <div key={r.symbol} className="my-3">
              <div className="mb-1 flex flex-wrap items-center gap-x-2">
                <strong className="font-mono">{r.symbol}</strong>
                <span className="text-ink2">{r.parts[0].industry}</span>
                <span className="ml-auto">
                  成本占比 <span className="font-mono">{r.share == null ? "—" : amount(r.share) + "%"}</span>
                </span>
              </div>
              <div className="h-1 overflow-hidden rounded-full bg-panel">
                <div className="h-full rounded-full bg-optic" style={{ width: (r.share ?? 0) + "%" }} />
              </div>
              {r.parts.map((p, i) => (
                <div key={i} className="mt-2 flex flex-wrap gap-x-3 text-ink2">
                  <span className="break-all">{p.name}</span>
                  {p.factor_day && (
                    <span className="font-mono-num text-gold">
                      {p.factor_day} 复权因子变化
                      <InfoTip label="复权核对说明" content="请核对股数与分红。" />
                    </span>
                  )}
                  {p.gap ? (
                    <span className="text-gold">{p.gap}</span>
                  ) : (
                    <>
                      <span>
                        市值 <b className="font-mono font-normal text-ink1">{amount(p.market_value)}</b>
                      </span>
                      <span>
                        {p.equity_pct == null ? "缺同日净值" : "占净值 " + amount(p.equity_pct) + "%"}
                      </span>
                      <span className="font-mono">
                        {p.delayed && "延迟 "}
                        {p.as_of?.replace("T", " ")}
                      </span>
                    </>
                  )}
                </div>
              ))}
            </div>
          ))}
          {!b.open_count && <p className="my-2 text-ink2">该组合没有未结持仓</p>}
        </details>
      ))}
    </div>
  );
}
