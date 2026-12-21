"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import type { ApiStrategyClusterItem as Cluster } from "@pgc-ai/api-contract";
import { MarketChange } from "@/components/shared/MarketChange";
import { isSubthemeCode, marketLabel, subthemeHref } from "@/lib/crossMarketApi";
import { setFilters } from "@/components/theme/discoveryRoute";

export function findCluster(clusters: Cluster[] | undefined, code: string) {
  return code ? clusters?.find((c) => c.cluster_code.toUpperCase() === code.toUpperCase()) : undefined;
}

export function clusterItems<T extends { symbol: string }>(items: T[], cluster?: Cluster): T[] {
  if (!cluster) return [...items];
  const symbols = new Set(cluster.symbols.map((s) => s.toUpperCase()));
  return items.filter((row) => symbols.has(row.symbol.toUpperCase()));
}

export function StrategyClusterStrip({ clusters, active, day }: {
  clusters: Cluster[]; active?: Cluster; day: string;
}) {
  const current = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    current.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [active?.cluster_code]);
  const visible = clusters.slice(0, 8);
  if (active && !visible.includes(active)) visible.splice(7, 1, active);
  return (
    <section aria-label="今日策略集群方向"
      className="flex min-w-0 shrink-0 items-center gap-2 whitespace-nowrap border-b border-hairline bg-panel px-2 py-1 text-[11px] text-ink1">
      <h3 className="shrink-0 font-semibold"><span className="hidden lg:inline">{day ? "当日" : "今日"}</span>策略集群<span className="hidden lg:inline">方向</span></h3>
      <div className="flex min-w-0 flex-1 gap-1 overflow-x-auto [scrollbar-width:none]">
        {visible.map((c) => (
          <button key={c.cluster_code} ref={c === active ? current : undefined} type="button" aria-pressed={c === active}
            onClick={() => setFilters({ cluster: c === active ? null : c.cluster_code })}
            className="inline-flex h-7 shrink-0 items-center gap-1 rounded-subtle border border-hairline px-2 hover:bg-subtle aria-pressed:border-optic aria-pressed:bg-subtle aria-pressed:font-semibold">
            {marketLabel(c.cluster_name, "策略集群")}
            <span className="font-mono-num tabular-nums">{Number.isFinite(c.stock_count) ? c.stock_count : "—"}只</span>
            {c.us_etf_symbol && Number.isFinite(c.us_etf_ret_1d) && (
              <span className="font-mono-num tabular-nums text-ink2">{c.us_etf_symbol} <MarketChange value={c.us_etf_ret_1d} /></span>
            )}
            {c.has_catalyst && <span role="img" aria-label="有消息催化" title="有消息催化" className="size-1.5 rounded-full bg-gold" />}
          </button>
        ))}
      </div>
      {active && isSubthemeCode(active.cluster_code) && (
        <Link className="shrink-0 hover:underline" href={subthemeHref(active.cluster_code, day || undefined)}>赛道详情 →</Link>
      )}
    </section>
  );
}

export function EmptyCluster({ cluster, opportunities }: { cluster: Cluster; opportunities: boolean }) {
  return (
    <div role="status" className="space-y-3 py-6 text-center text-xs text-ink1">
      <p className="font-mono-num tabular-nums">
        {opportunities ? "当前范围" : "当前策略"}下「{marketLabel(cluster.cluster_name, "策略集群")}」暂无入选（全策略集中命中 {Number.isFinite(cluster.stock_count) ? cluster.stock_count : "—"} 只）
      </p>
      <div className="flex flex-wrap justify-center gap-2">
        <button className="desk-button" onClick={() => setFilters({ scene: "opportunities", scope: "all", mode: "radar" })}>
          切到全机会视图
        </button>
        <button className="desk-button" onClick={() => setFilters({ cluster: null })}>清除集群筛选</button>
      </div>
    </div>
  );
}
