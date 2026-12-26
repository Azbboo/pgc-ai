"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { clusterScreenerHref, crossMarketQuery, isSubthemeCode, subthemeHref } from "@/lib/crossMarketApi";
import { MarketChange } from "@/components/shared/MarketChange";
import type { BriefMarkets } from "./briefCrossMarket";

function Row({ href, children }: { href?: string; children: ReactNode }) {
  const style = "flex flex-wrap items-center gap-x-2 gap-y-0.5 rounded-subtle border border-hairline bg-panel px-2 py-1.5";
  return href ? <Link className={style + " hover:border-optic hover:underline"} href={href}>{children}</Link>
    : <div className={style}>{children}</div>;
}

function unique(codes: string[]) {
  return codes.length === 1 ? codes[0] : "";
}

function Domestic({ summary, day }: { summary: BriefMarkets; day: string }) {
  // Older briefs carry names only. Resolve them exclusively against the observation date.
  const missing = [...summary.themes, ...summary.clusters].some((row) => !row.code);
  const { data } = useQuery({ ...crossMarketQuery(day, false), enabled: missing && !!day });
  const dated = data?.trade_date === day ? data : undefined;
  return (
    <section className="space-y-2 rounded-card border border-hairline bg-subtle p-3">
      <h3 className="flex flex-wrap items-center justify-between gap-1 font-semibold">
        细分初动与策略集群
        {summary.day && <time className="text-[11px] font-normal text-ink2">交易日 {summary.day}</time>}
      </h3>
      <div className="flex flex-wrap gap-1.5">
        {summary.latent.map((row, i) => (
          <Row key={"latent" + i} href={!row.code ? undefined : isSubthemeCode(row.code) ? subthemeHref(row.code, day)
            : "/theme?" + new URLSearchParams({ sector: row.code, level: "CONCEPT", day })}>
            <span className="rounded-subtle border border-gold/45 bg-gold/15 px-1 text-[11px] text-ink1">{row.stage}</span>
            {row.name} <span className="text-ink2">{row.stocks.join("、")}</span>
          </Row>
        ))}
        {summary.themes.map((row, i) => {
          const code = row.code || unique((dated?.subthemes ?? []).filter((p) => p.subtheme_name === row.name).map((p) => p.subtheme_code));
          return (
            <Row key={i} href={code ? subthemeHref(code, day) : undefined}>
              <span className="rounded-subtle border border-gold/45 bg-gold/15 px-1 text-[11px] text-ink1">{row.stage}</span>
              {row.name}
              {row.hits && <span className="text-ink2">策略 {row.hits} 只</span>}
            </Row>
          );
        })}
        {summary.clusters.map((row, i) => {
          const code = row.code || unique((dated?.strategy_clusters ?? []).filter((c) => c.cluster_name === row.name).map((c) => c.cluster_code));
          return (
            <Row key={"cluster" + i} href={code ? clusterScreenerHref(code, day) : undefined}>
              {row.name} <span className="text-ink2">{row.strategies ?? ""}策略 · {row.stocks}只</span>
            </Row>
          );
        })}
      </div>
    </section>
  );
}

export function BriefCrossMarketSummary({ summary, tradeDate }: { summary: BriefMarkets; tradeDate: string }) {
  if (!summary.overseas.length && !summary.domestic) return null;
  return (
    <div className="mb-4 space-y-2 font-mono-num text-xs tabular-nums text-ink1">
      {!!summary.overseas.length && (
        <section className="space-y-1.5 rounded-card border border-hairline bg-subtle p-3">
          <h3 className="mb-2 font-semibold">隔夜美股板块风向</h3>
          {summary.overseas.map((row, i) => (
            <Row key={i} href={row.code ? subthemeHref(row.code, tradeDate) : undefined}>
              {row.side === "strong"
                ? <b className="text-up" style={{ color: "color-mix(in srgb, var(--up) 76%, var(--ink-1))" }}>领涨</b>
                : <b className="text-down" style={{ color: "color-mix(in srgb, var(--down) 76%, var(--ink-1))" }}>领跌</b>}
              <span>{row.name}</span>
              {row.date && <time className="text-[11px] text-ink2">美股 {row.date}</time>}
              <span className="ml-auto whitespace-nowrap text-ink2">
                1日 <MarketChange value={row.one} digits={2} /> · 5日 <MarketChange value={row.five} digits={2} />
              </span>
            </Row>
          ))}
        </section>
      )}
      {summary.domestic && <Domestic summary={summary} day={summary.day || tradeDate} />}
    </div>
  );
}
