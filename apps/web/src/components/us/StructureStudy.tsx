"use client";

import { useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ApiUsGexStructureResponse } from "@pgc-ai/api-contract";
import { fmtGex, fmtIntCount, fmtUsd, pairChainRows } from "@/lib/usOptionsHelpers";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { StrikeLocation } from "./strikeLocation";
import { ChainFilters, type ChainProps } from "./ChainFilters";
import { UsGexProfileChart } from "./UsGexProfileChart";
import { OptionTermTooltip } from "./OptionTermTooltip";

type Props = ChainProps &
  StrikeLocation & { structure: ApiUsGexStructureResponse | null; mismatch: boolean; refresh: () => void };

export function StructureStudy({
  chain,
  expirations,
  structure: s,
  loading,
  mismatch,
  refresh,
  located,
  locate,
}: Props) {
  const table = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (located === null) return;
    const box = table.current;
    const row = box?.querySelector<HTMLTableRowElement>("tr[data-located=true]");
    if (box && row) {
      const offset = row.getBoundingClientRect().top - box.getBoundingClientRect().top;
      box.scrollTop += offset - (box.clientHeight - row.offsetHeight) / 2;
    }
  }, [located]);
  const [order, setOrder] = useState<"strike" | "interest" | "gamma">("interest");
  const patch = useTerminalStore((state) => state.setUsChainLayout);
  const select = useTerminalStore((state) => state.setUsSelectedContract);
  const rows = useMemo(() => {
    if (!chain) return [];
    const byStrike = new Map(s?.per_strike?.map((r) => [r.strike, r]));
    const paired = pairChainRows(chain.calls ?? [], chain.puts ?? [], chain.spot_price);
    return paired
      .map((row) => {
        const gamma = byStrike.get(row.strike)?.net_gex;
        const call = row.call?.open_interest;
        const put = row.put?.open_interest;
        const interest = call == null || put == null ? null : call + put;
        return { ...row, interest, gamma };
      })
      .sort((a, b) =>
        order === "interest"
          ? (b.interest ?? -1) - (a.interest ?? -1)
          : order === "gamma" && s?.has_gex
            ? Math.abs(b.gamma ?? 0) - Math.abs(a.gamma ?? 0)
            : a.strike - b.strike
      );
  }, [chain, s, order]);
  const interest = (s?.total_call_oi ?? 0) + (s?.total_put_oi ?? 0);
  const complete = !!s && s.known_interest === s.contracts_count && interest > 0;
  const spot = s?.spot;
  const distance = (n?: number | null) =>
    spot && spot > 0 && n && n > 0 ? fmtPct(100 * (n / spot - 1)) : "";
  return (
    <section
      aria-label="期权结构研究"
      className="flex min-h-0 flex-1 flex-col overflow-auto rounded-card bg-panel text-xs"
    >
      <ChainFilters {...{ chain, expirations, loading }} />
      {!s ? (
        <div className="m-auto max-w-sm px-4 py-10 text-center text-ink2" role="status">
          <p>
            {loading
              ? "正在核对合约…"
              : mismatch
                ? "行情已更新，等待同一快照的结构"
                : "该到期日暂无可核对的结构数据"}
          </p>
          <button className="mt-3 rounded-subtle bg-subtle px-3 py-2 text-optic" type="button" onClick={refresh}>
            重新读取
          </button>
        </div>
      ) : (
        <div className="space-y-2 px-3 pb-3">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 py-1 text-ink2">
            <span>
              快照正股 <b className="font-mono-num text-ink1">{spot && spot > 0 ? fmtUsd(spot) : "—"}</b>
            </span>
            <span>
              持仓覆盖{" "}
              <b className="font-mono-num text-ink1">
                {s.known_interest} / {s.contracts_count}
              </b>
            </span>
            {!!s.estimated_gamma && (
              <span>
                <b className="font-mono-num text-gold">{s.estimated_gamma}</b> 份合约估算{" "}
                <OptionTermTooltip term="Gamma" />
              </span>
            )}
            <span className="ml-auto">
              净 <OptionTermTooltip term="GEX" />{" "}
              <b className="font-mono-num text-ink1">{s.has_gex ? fmtGex(s.total_net_gex) : "—"}</b> 美元
            </span>
          </div>
          {!!s.incomplete?.length && (
            <p className="rounded-subtle bg-gold/10 px-3 py-2 leading-5 text-gold">{s.incomplete.join("，")}。</p>
          )}
          <div className="grid grid-cols-2 gap-2 rounded-subtle bg-rail px-3 py-3 sm:grid-cols-4">
            {(
              [
                ["Call", s.call_wall, "text-up"],
                ["Put", s.put_wall, "text-down"],
                ["Max Pain", s.max_pain, "text-gold"],
                ["净敞口换向", s.zero_gamma_flip, "text-optic"],
              ] as const
            ).map(([term, n, color]) => (
              <div key={term}>
                <span className="text-ink2">
                  <OptionTermTooltip term={term} />
                  {term === "Call" || term === "Put" ? " 墙" : ""}
                </span>
                <div className="font-mono-num mt-0.5 flex flex-wrap items-center gap-x-1.5">
                  <b className={"text-sm " + color}>{n && n > 0 ? fmtUsd(n) : "—"}</b>
                  <span className="text-[10px] text-ink2">{distance(n)}</span>
                </div>
              </div>
            ))}
          </div>
          {complete && (
            <div>
              <div className="font-mono-num mb-1 flex justify-between">
                <span className="text-up">看涨持仓 {fmtIntCount(s.total_call_oi)}</span>
                <span className="text-down">看跌持仓 {fmtIntCount(s.total_put_oi)}</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-subtle bg-down/75">
                <div
                  className="h-full rounded-subtle bg-up"
                  style={{ width: ((s.total_call_oi ?? 0) / interest) * 100 + "%" }}
                />
              </div>
            </div>
          )}
          <div
            className={
              "grid gap-2 " + (s.has_gex ? "xl:grid-cols-[minmax(150px,1fr)_minmax(325px,1.8fr)]" : "")
            }
          >
            {s.has_gex && (
              <div className="h-[clamp(245px,32vh,370px)] rounded-subtle bg-rail">
                <UsGexProfileChart key={s.underlying + s.expiration} structure={s} {...{ located, locate }} />
              </div>
            )}
            <div className="min-w-0">
              <div className="flex flex-wrap gap-1 py-1" role="group" aria-label="行权价排序">
                {(["interest", "strike", "gamma"] as const).map((key) => (
                  <button
                    key={key}
                    type="button"
                    disabled={key === "gamma" && !s.has_gex}
                    aria-pressed={key === order}
                    className="h-7 rounded-subtle px-2 text-ink2 aria-pressed:bg-subtle aria-pressed:text-ink1 disabled:opacity-50"
                    onClick={() => setOrder(key)}
                  >
                    {{ interest: "持仓集中度", strike: "行权价", gamma: "敞口绝对值" }[key]}
                  </button>
                ))}
              </div>
              <div ref={table} className="max-h-[calc(32vh-36px)] min-h-36 overflow-auto">
                <table className="font-mono-num w-full border-separate border-spacing-0 whitespace-nowrap text-right">
                  <thead className="sticky top-0 bg-panel text-[11px] text-ink2">
                    <tr>
                      {["行权价", "看涨", "看跌", "占比", "净敞口"].map((t) => (
                        <th key={t} className="px-1 py-1 text-right font-medium">
                          {t}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr
                        key={r.strike}
                        data-located={r.strike === located}
                        className="hover:bg-subtle data-[located=true]:bg-optic/15"
                      >
                        <th className={"px-1 " + (r.isAtm ? "text-gold" : "")}>
                          <button
                            type="button"
                            aria-pressed={located === r.strike}
                            onClick={() => locate(r.strike)}
                            className="h-8 w-full text-right hover:text-optic aria-pressed:text-optic"
                          >
                            {r.strike}
                          </button>
                        </th>
                        {[r.call, r.put].map((c, i) => (
                          <td key={i}>
                            {c ? (
                              <button
                                aria-label={"查看合约 " + c.occ_symbol}
                                title={c.occ_symbol}
                                className={
                                  "h-8 w-full rounded-subtle px-1 text-right hover:bg-optic/10 " +
                                  (i ? "text-down" : "text-up")
                                }
                                onClick={() => {
                                  select(c);
                                  patch({ usChainView: "chain", usChainRange: "all", usChainSide: "both" });
                                }}
                              >
                                {fmtIntCount(c.open_interest)}
                              </button>
                            ) : (
                              "—"
                            )}
                          </td>
                        ))}
                        <td className="px-1">
                          {complete && r.interest != null
                            ? fmtPct((r.interest / interest) * 100, 1, false)
                            : "—"}
                        </td>
                        <td className="px-1">{s.has_gex ? fmtGex(r.gamma) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
          <details className="rounded-subtle bg-rail px-3 py-1 leading-5 text-ink2">
            <summary className="cursor-pointer py-1 font-semibold text-ink1">估算口径与局限</summary>
            <p>
              仅统计该到期日返回的合约。两侧持仓量最大的行权价为墙位，最大痛点按已知行权价中到期内在价值合计最小的位置计算。百分比相对快照正股价。
            </p>
            <p>
              净敞口按标的变动 1% 估算，采用看涨为正、看跌为负的假设。每份持仓的绝对敞口按 Gamma × 100 × 股价²
              × 1% 计算。换向位置用相邻行权价的净敞口插值，取最靠近股价的一处。
            </p>
            <p>
              缺少有效 Gamma 时，使用隐含波动率和剩余自然日估算，年利率假设
              4.5%，股息率为零。持仓量可能滞后于价格，无法据此确认实际对冲方向。分布图展示距正股价最近的至多
              14 档。
            </p>
          </details>
        </div>
      )}
    </section>
  );
}
