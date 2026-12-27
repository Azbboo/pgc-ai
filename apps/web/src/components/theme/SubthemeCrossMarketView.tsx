"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { List, RefreshCw, Search } from "lucide-react";
import type { ApiSubthemePulse as Pulse, ApiUSSectorTrend } from "@pgc-ai/api-contract";
import { crossMarketQuery, marketLabel } from "@/lib/crossMarketApi";
import { ApiError } from "@/lib/httpClient";
import { FetchingBar } from "@/components/shared/FetchingBar";
import { MarketChange } from "@/components/shared/MarketChange";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { DiscoveryDay } from "./DiscoveryDay";
import { setFilters, stripSectorPrefix } from "./discoveryRoute";
import { LatentPlanButton, StageBadge, SubthemeDetailPane } from "./SubthemeDetailPane";

const stages = [
  ["", "全部"], ["EARLY_IGNITION", "初动"], ["FERMENTING", "发酵"], ["CROWDED", "拥挤"], ["NEUTRAL", "观察"],
] as const;
const sorts = [
  ["early_ignition_score", "初动评分"], ["avg_pct", "当日涨跌"], ["rs_20d_pct", "20日超额"],
  ["strategy_cluster_cnt", "策略集群"], ["us_etf_ret_1d", "美股单日"],
] as const;
type SortKey = (typeof sorts)[number][0];

export function subthemeRows(
  rows: Pulse[], trends: Map<string, ApiUSSectorTrend>, stage: string, search: string, sort: SortKey
) {
  const q = search.trim().toUpperCase();
  return rows.filter((row) => {
    if (stage && row.stage !== stage) return false;
    if (!q) return true;
    const us = trends.get(row.subtheme_code);
    return [row.subtheme_name, row.us_etf_symbol, us?.symbol, us?.name_cn, ...row.strategy_cluster_symbols,
      ...row.top_members.flatMap((m) => [m.name, m.symbol]),
      ...(us?.leaders ?? []).flatMap((l) => [l.name_cn, l.symbol]),
    ].some((v) => v?.toUpperCase().includes(q));
  }).sort((a, b) => {
    const x = a[sort], y = b[sort];
    return Number.isFinite(x) && Number.isFinite(y) ? y! - x! : Number(Number.isFinite(y)) - Number(Number.isFinite(x));
  });
}

function select(code?: string) {
  setFilters({ panel: "subtheme", subtheme: code, sector: null });
}

export function SubthemeToggle({ active, onChange }: { active: boolean; onChange?: () => void }) {
  return (
    <button
      type="button"
      className="desk-button shrink-0 whitespace-nowrap aria-pressed:!border-optic aria-pressed:!bg-subtle aria-pressed:!text-ink1"
      aria-pressed={active}
      onClick={onChange ?? (() => setFilters({ panel: "list", subtheme: null, sector: null }))}
    >
      细分对标
    </button>
  );
}

export function SubthemeCrossMarketView({ day, selectedSubtheme, mobileDetail, embedded = false }: {
  day: string; selectedSubtheme: string; mobileDetail: boolean; embedded?: boolean;
}) {
  const [stage, setStage] = useState("");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState<SortKey>("early_ignition_score");
  const query = useQuery(crossMarketQuery(day));
  const data = query.data;
  const all = data?.subthemes ?? [];
  const trends = new Map(data?.us_trends.map((t) => [t.subtheme_code, t]));
  const rows = subthemeRows(all, trends, stage, search, sort);
  const selected = selectedSubtheme ? all.find((p) => p.subtheme_code.toUpperCase() === selectedSubtheme) : rows[0];
  const reset = () => {
    setStage("");
    setSearch("");
    select();
  };
  const refresh = () => void query.refetch();
  return (
    <div
      data-preview-day={day || undefined}
      className={
        embedded
          ? "relative flex h-full min-h-0 flex-col overflow-hidden bg-app text-xs text-ink1"
          : "relative flex h-[calc(100dvh-100px)] min-h-0 flex-col overflow-hidden bg-app text-xs text-ink1 md:h-[calc(100dvh-44px)] lg:h-full"
      }
    >
      <FetchingBar active={query.isFetching} />
      <div className="pgc-market-nav flex h-9 min-w-0 shrink-0 items-center gap-1 border-b border-hairline bg-panel px-2.5">
        <div className="flex min-w-0 items-center gap-1 overflow-x-auto [scrollbar-width:none]">
          {!embedded && (
            <>
              <button type="button" aria-label="板块榜单" className="desk-button shrink-0"
                onClick={() => setFilters({ panel: "list", subtheme: null, sector: null })}>
                <List size={15} /><span className="hidden sm:inline">板块榜单</span>
              </button>
              <SubthemeToggle active />
            </>
          )}
          <DiscoveryDay day={day} asOf={data?.trade_date ?? undefined} change={(day) => setFilters({ day })} />
          <button type="button" className="desk-button shrink-0" aria-label="刷新题材数据" disabled={query.isFetching} onClick={refresh}>
            <RefreshCw size={14} className={query.isFetching ? "animate-spin" : ""} />
          </button>
        </div>
      </div>
      {!!data?.latent_directions?.length && (
        <section aria-label="盘后潜伏" className="desk-scroll flex shrink-0 items-center gap-3 overflow-x-auto whitespace-nowrap border-b border-hairline bg-panel px-3 py-1.5 font-mono-num tabular-nums">
          <h2 className="font-semibold">{day ? "当日" : "今日"}盘后潜伏 <span className="text-ink2">≤2方向 / ≤5股</span></h2>
          {data.latent_directions.map((d) => (
            <div key={d.code} className="flex items-center gap-2 border-l border-hairline pl-3">
              <span className="rounded-subtle border border-gold/45 bg-gold/15 px-1 text-ink1">
                {d.wave === "WAVE2" ? "二波重启" : "一浪初动"}
              </span>
              {d.source === "SUBTHEME_18" ? (
                <button className="font-semibold hover:underline" onClick={() => select(d.code)}>{marketLabel(d.name)}</button>
              ) : (
                <Link className="font-semibold hover:underline" href={"/theme?" + new URLSearchParams({
                  sector: stripSectorPrefix(d.code), level: "CONCEPT", day: data.trade_date ?? day,
                })}>{marketLabel(d.name)}</Link>
              )}
              <MarketChange value={d.avg_pct} digits={2} />
              {d.picks.map((m) => (
                <span key={m.symbol} className="inline-flex items-center gap-1" title={marketLabel(m.latent_reason)}>
                  {marketLabel(m.name)} {!day && <LatentPlanButton symbol={m.symbol} name={m.name} />}
                </span>
              ))}
            </div>
          ))}
        </section>
      )}
      {query.isError && (
        <div role="alert" className="flex flex-wrap items-center justify-center gap-2 bg-panel p-3">
          {query.error instanceof ApiError && query.error.status === 401 ? "请重新登录后查看细分赛道" :
            data ? "更新失败，仍显示上次数据" : "暂时无法读取赛道行情，请检查网络"}
          <button type="button" className="desk-button" onClick={refresh}>重新加载</button>
        </div>
      )}
      {query.isPending && (
        <div role="status" className="space-y-3 p-4 text-ink2">
          正在读取细分赛道…
          {[1, 2, 3, 4].map((k) => <div key={k} className="h-16 animate-pulse rounded-card bg-subtle" />)}
        </div>
      )}
      {data && (
        <div className="pgc-section-row flex min-h-0 flex-1">
          <aside aria-label="细分赛道" className={(mobileDetail ? "hidden" : "flex") +
            " w-full min-w-0 flex-col bg-panel lg:flex lg:w-[320px] lg:shrink-0 xl:w-[338px]"}>
            <div className="space-y-2 border-b border-hairline p-2">
              <div role="group" aria-label="筛选赛道阶段" className="grid grid-cols-5 gap-0.5 text-[11px]">
                {stages.map(([key, label]) => (
                  <button type="button" key={key} aria-pressed={stage === key}
                    className="h-7 whitespace-nowrap rounded-subtle border border-transparent text-ink2 hover:bg-subtle aria-pressed:border-optic aria-pressed:bg-subtle aria-pressed:text-ink1"
                    onClick={() => { setStage(key); select(); }}>
                    {label} <span className="font-mono-num tabular-nums">{key ? all.filter((p) => p.stage === key).length : all.length}</span>
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-1">
                <label className="flex h-8 min-w-0 flex-1 items-center gap-1 rounded-subtle border border-hairline bg-subtle px-2 focus-within:border-optic">
                  <Search size={14} className="shrink-0 text-ink2" />
                  <input type="search" aria-label="搜索赛道或个股" value={search} placeholder="赛道、简称或代码"
                    className="w-full min-w-0 bg-transparent outline-none placeholder:text-ink2"
                    onChange={(e) => { setSearch(e.target.value); if (selectedSubtheme) select(); }} />
                </label>
                <PrecisionSelect<SortKey> aria-label="赛道排序" value={sort} options={sorts} onChange={setSort} />
              </div>
            </div>
            <div className="desk-scroll min-h-0 flex-1 overflow-y-auto">
              {rows.map((p) => (
                <button type="button" key={p.subtheme_code} aria-pressed={p === selected} onClick={() => select(p.subtheme_code)}
                  className="block w-full space-y-1.5 border-b border-l-2 border-hairline border-l-transparent px-2.5 py-2 text-left hover:bg-subtle aria-pressed:border-l-optic aria-pressed:bg-subtle">
                  <span className="flex items-center gap-1.5">
                    <strong className="truncate text-[13px]">{marketLabel(p.subtheme_name, "细分赛道")}</strong>
                    <StageBadge stage={p.stage} />
                    <span className="ml-auto font-semibold"><MarketChange value={p.avg_pct} digits={2} /></span>
                  </span>
                  <span className="flex items-center justify-between gap-1 font-mono-num text-[11px] tabular-nums text-ink2">
                    <span>20日超额 <MarketChange value={p.rs_20d_pct} /></span>
                    <span>初动评分 <b className="text-ink1">{Number.isFinite(p.early_ignition_score) ? p.early_ignition_score.toFixed(1) : "—"}</b></span>
                  </span>
                  <span className="flex items-center gap-2 whitespace-nowrap font-mono-num text-[11px] tabular-nums text-ink2">
                    <span>策略集群 {Number.isFinite(p.strategy_cluster_cnt) ? p.strategy_cluster_cnt : "—"}只</span>
                    <span>72h催化 {Number.isFinite(p.catalyst_cnt_72h) ? p.catalyst_cnt_72h : "—"}条</span>
                    <span className="ml-auto rounded-full border border-hairline bg-panel px-1.5 py-0.5">
                      {p.us_etf_symbol} <MarketChange value={p.us_etf_ret_1d} />
                    </span>
                  </span>
                </button>
              ))}
              {!rows.length && (
                <div role="status" className="space-y-2 p-6 text-center">
                  <p>{all.length ? "没有符合条件的赛道" : "当日暂无赛道记录"}</p>
                  {!!all.length && <button className="desk-button" onClick={reset}>清除筛选</button>}
                </div>
              )}
            </div>
          </aside>
          <section key={(selected?.subtheme_code ?? "") + day} aria-label="细分赛道详情"
            className={(mobileDetail ? "block" : "hidden") + " desk-scroll min-w-0 flex-1 overflow-y-auto bg-panel lg:block"}>
            {selected ? (
              <SubthemeDetailPane selected={selected} trend={trends.get(selected.subtheme_code)} day={day} onBack={() => select()} />
            ) : selectedSubtheme && (
              <div role="status" className="p-8 text-center">
                <p className="mb-3">所选赛道当日暂无记录</p>
                <button className="desk-button" onClick={reset}>返回赛道列表</button>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
