"use client";

import { useState } from "react";
import type { ApiStressPoint, ApiStressResponse } from "@pgc-ai/api-contract";
import { fmtGreek, fmtSignedUsd, fmtUsd } from "@/lib/usOptionsHelpers";
import { OptionTermTooltip } from "./OptionTermTooltip";

const fields = { pnl: "净盈亏", delta: "Delta", vega: "Vega" } as const;
type Key = keyof typeof fields;
function show(v: number | null, k: Key) {
  return v == null ? "—" : k === "pnl" ? fmtSignedUsd(v) : fmtGreek(v, 2);
}

export function StressMatrix({ report }: { report: ApiStressResponse }) {
  const [metric, setMetric] = useState<Key>("pnl");
  const { results, inputs } = report;
  const max = Math.max(1, ...results.flatMap((r) => r.points.map((p) => Math.abs(p[metric] ?? 0))));
  const touch = (p: ApiStressPoint) => {
    const value = p[metric];
    if (value == null)
      return (
        <span className="block max-w-36 whitespace-normal text-right text-[11px] text-ink2">
          {p.reason || "资料不足"}
        </span>
      );
    return (
      <div className="relative space-y-1 py-1">
        <strong
          className={value === 0 || metric !== "pnl" ? "text-ink1" : value > 0 ? "text-up" : "text-down"}
        >
          {show(value, metric)}
        </strong>
        <div className="relative h-1.5 overflow-hidden rounded-full bg-subtle">
          <div
            className={
              "absolute h-full rounded-full " +
              (metric === "pnl" ? (value > 0 ? "bg-up" : "bg-down") : "bg-optic")
            }
            style={{ [value >= 0 ? "left" : "right"]: "50%", width: (Math.abs(value) * 50) / max + "%" }}
          />
        </div>
      </div>
    );
  };
  const items = [
    ["净权利金支出", ...results.map((r) => fmtUsd(r.premium))],
    ["往返成本", ...results.map((r) => fmtUsd(r.roundtrip_cost))],
    ["基准估值损益", ...results.map((r) => fmtSignedUsd(r.base_pnl))],
    [
      "到期最大盈利",
      ...results.map((r) =>
        r.mixed_expiry ? "跨期待核" : r.max_profit == null ? "无上限" : fmtUsd(r.max_profit)
      ),
    ],
    [
      "到期最大亏损",
      ...results.map((r) =>
        r.mixed_expiry ? "跨期待核" : r.max_loss == null ? "无上限" : fmtUsd(r.max_loss)
      ),
    ],
  ];
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center gap-1.5 py-2">
        {results.length > 2 && (
          <span className="w-full text-[10px] text-ink2 md:hidden">左右滑动查看完整方案</span>
        )}
        <span className="mr-auto text-sm font-semibold">
          估值比较 <span className="text-[11px] font-normal text-ink2">美元 · 扣往返费用及滑点</span>
        </span>
        {(Object.keys(fields) as Key[]).map((k) => (
          <button
            key={k}
            onClick={() => setMetric(k)}
            aria-pressed={k === metric}
            className="rounded-subtle px-2 py-1.5 text-ink2 aria-pressed:bg-optic/10 aria-pressed:text-optic"
          >
            {k === "pnl" ? fields[k] : <OptionTermTooltip term={fields[k]} />}
          </button>
        ))}
      </div>
      <div className="overflow-auto rounded-subtle bg-rail p-1">
        <table className="font-mono-num w-full border-separate border-spacing-0 text-right max-sm:text-[11px] max-sm:[&_td]:!px-1 max-sm:[&_th]:!px-1 [&_td]:px-2 [&_td]:py-1.5 [&_th]:px-2 [&_th]:py-2">
          <thead>
            <tr>
              <th className="sticky left-0 z-[2] min-w-28 max-sm:min-w-[86px] bg-rail text-left text-ink2">
                情景 / 标的价
              </th>
              {results.map((r) => (
                <th className="min-w-32 max-sm:min-w-[94px] max-w-52 break-all" key={r.name}>
                  {r.name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {inputs.shocks.map((c, i) => (
              <tr key={c.name}>
                <th className="sticky left-0 z-[1] max-w-40 break-all bg-rail text-left font-medium">
                  {c.name}
                  <span className="block text-[11px] text-ink2">
                    {fmtUsd(results[0].points[i].spot)} · {c.days} 天
                  </span>
                </th>
                {results.map((r) => (
                  <td key={r.name}>{touch(r.points[i])}</td>
                ))}
              </tr>
            ))}
            {items.map(([title, ...values]) => (
              <tr key={title} className="text-ink2">
                <th className="sticky left-0 z-[1] bg-rail text-left font-normal">{title}</th>
                {values.map((v, i) => (
                  <td className="whitespace-nowrap text-ink1" key={results[i].name}>
                    {v}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 leading-5 text-ink2">
        每张按 100
        股。权利金支出为负时代表净收入。各腿以同一估值日及零股息率计算，经过天数按自然日计，首次到期按内在价值结算。未计提前行权或指派。
      </p>
    </div>
  );
}
