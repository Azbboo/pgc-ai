"use client";

import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { updateStockList, useTodayPlanSymbols } from "@/lib/stockLists";
import { useRouter } from "next/navigation";
import { ArrowLeft, ArrowUpRight } from "lucide-react";
import type { ReactNode } from "react";
import type { ApiSubthemePulse as Pulse, ApiUSSectorTrend } from "@pgc-ai/api-contract";
import { MarketChange } from "@/components/shared/MarketChange";
import { clusterScreenerHref, marketLabel, subthemeStageMeta } from "@/lib/crossMarketApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { useSectorActions } from "./useSectorActions";
import { replayStock } from "./discoveryRoute";

function number(n: number | null, digits = 0, unit = "") {
  return n != null && Number.isFinite(n) ? n.toFixed(digits) + unit : "—";
}

export function StageBadge({ stage }: { stage: Pulse["stage"] }) {
  const meta = subthemeStageMeta(stage);
  return <span className={"shrink-0 rounded-subtle border px-1.5 py-0.5 text-[11px] " + meta.className}>{meta.label}</span>;
}

function Metric({ title, rows }: { title: string; rows: [string, ReactNode][] }) {
  return (
    <div className="rounded-card border border-hairline bg-subtle p-3">
      <h3 className="mb-2 font-semibold">{title}</h3>
      <dl className="space-y-1.5 font-mono-num text-[11px] tabular-nums sm:text-xs">
        {rows.map(([label, value]) => (
          <div key={label} className="flex flex-wrap items-baseline justify-between gap-x-1">
            <dt className="text-ink2">{label}</dt><dd>{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function Metrics({ p }: { p: Pulse }) {
  return (
    <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">
      <Metric title="A股强弱" rows={[
        ["平均涨跌", <MarketChange key="avg" value={p.avg_pct} digits={2} />],
        ["红盘占比", number(p.red_ratio_pct, 1, "%")],
        ["上涨/样本", number(p.adv_count) + "/" + number(p.member_count)],
        ["涨停", number(p.zt_cnt, 0, "只")],
      ]} />
      <Metric title="相对超额" rows={[
        ["1日超额", <MarketChange key="one" value={p.rs_1d_pct} digits={2} />],
        ["5日超额", <MarketChange key="five" value={p.rs_5d_pct} digits={2} />],
        ["20日超额", <MarketChange key="twenty" value={p.rs_20d_pct} digits={2} />],
      ]} />
      <Metric title="资金量能" rows={[
        ["当日净流", <MarketChange key="net" value={p.mf_net_yi} unit="亿" digits={2} />],
        ["5日净流", <MarketChange key="net5" value={p.mf_net_5d_yi} unit="亿" digits={2} />],
        ["5日量比", number(p.vol_ratio_5d, 2)],
        ["成交额", number(p.amount_yi, 1, "亿")],
      ]} />
      <Metric title="多维验证" rows={[
        ["策略集群", number(p.strategy_cluster_cnt, 0, "只")],
        ["72h催化", number(p.catalyst_cnt_72h, 0, "条")],
        ["3日排名变化", <MarketChange key="rank" value={p.rank_delta_3d} digits={0} unit="位" />],
      ]} />
    </div>
  );
}

function UsComparison({ trend, p }: { trend?: ApiUSSectorTrend; p: Pulse }) {
  const returns = trend ? [trend.ret_1d, trend.ret_5d, trend.ret_20d] :
    [p.us_etf_ret_1d, p.us_etf_ret_5d, p.us_etf_ret_20d];
  const date = trend?.us_trade_date ?? p.us_trade_date;
  return (
    <section aria-label="美股对标" className="space-y-2 rounded-card border border-hairline p-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 className="font-semibold">美股对标</h3>
        <span className="font-mono-num tabular-nums">{trend?.symbol || p.us_etf_symbol} {marketLabel(trend?.name_cn)}</span>
        {date && <time className="ml-auto font-mono-num text-[11px] tabular-nums text-ink2">美股交易日 {date}</time>}
      </div>
      {returns.some(Number.isFinite) ? (
        <div className="grid grid-cols-3 gap-1 rounded-subtle bg-subtle p-2 font-mono-num tabular-nums text-ink2">
          {[1, 5, 20].map((period, i) => <span key={period}>{period}日 <MarketChange value={returns[i]} digits={2} /></span>)}
        </div>
      ) : <p className="text-ink2">美股对标行情待同步</p>}
      {!!trend?.leaders.length && (
        <div className="grid gap-x-4 gap-y-1.5 sm:grid-cols-2 xl:grid-cols-3">
          {trend.leaders.map((l) => (
            <div key={l.symbol} className="flex items-center justify-between gap-1 font-mono-num text-[11px] tabular-nums">
              <span className="truncate">{l.symbol} {marketLabel(l.name_cn)}</span>
              <span className="shrink-0 text-ink2">1日 <MarketChange value={l.ret_1d} /> · 5日 <MarketChange value={l.ret_5d} /></span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function LatentPlanButton({ symbol, name }: { symbol: string; name: string }) {
  const client = useQueryClient();
  const planned = useTodayPlanSymbols().has(symbol);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  if (hidden) return null;
  return <button className="desk-button !px-1" disabled={planned}
    onClick={() => void updateStockList("plan", symbol, marketLabel(name), client, false, "盘后潜伏")}>
    {planned ? "已在预案" : "+预案"}
  </button>;
}

function Members({ p, day }: { p: Pulse; day: string }) {
  const router = useRouter();
  const { handleAddWatchlist, handleAddBattlePlan } = useSectorActions();
  const quickView = useTerminalStore((s) => s.selectStock);
  const onContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const hits = new Set(p.strategy_cluster_symbols.map((s) => s.toUpperCase()));
  const members = [...p.top_members].sort((a, b) => Number(!!b.latent_selected) - Number(!!a.latent_selected));
  const queue = { title: marketLabel(p.subtheme_name), items: members.map(({ name, symbol }) => ({ name, symbol })) };
  const onQuickViewStock = (symbol: string) => day ? router.push(replayStock(symbol, day)) : quickView(symbol, true, queue);
  return (
    <section aria-label="核心成分股">
      <h3 className="mb-2 font-semibold">核心成分股</h3>
      {!p.top_members.length ? <p className="text-ink2">当日暂无成分股明细</p> : (
        <div className="overflow-x-auto">
          <table className="w-full whitespace-nowrap text-right font-mono-num text-[11px] tabular-nums sm:text-xs">
            <thead className="bg-subtle text-ink2">
              <tr className="[&>th]:px-1 [&>th]:py-2 [&>th]:font-normal">
                <th className="text-left">代码 / 简称</th><th>当日涨跌</th><th>成交额(亿)</th><th>快捷操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline">
              {members.map(({ symbol, name, pct_chg, amount_yi, latent_selected, latent_wave, latent_reason }) => (
                <tr key={symbol} className="cursor-pointer hover:bg-subtle [&>td]:px-1 [&>td]:py-1.5"
                  data-preview-symbol={symbol} data-stock-name={marketLabel(name)} data-preview-day={day || undefined}
                  onClick={() => onQuickViewStock(symbol)}
                  onContextMenu={(e) => {
                    if (day || hidden) return;
                    e.preventDefault();
                    onContextMenu({ symbol, name, x: e.clientX, y: e.clientY });
                  }}>
                  <td className="text-left">
                    <button type="button" aria-label={(day ? "回放" : "看图") + marketLabel(name)} className="text-left hover:underline">
                      <b className="block sm:inline">{marketLabel(name)}</b> <span className="text-ink2">{symbol.slice(0, 6)}</span>
                    </button>
                    {latent_selected && (
                      <div className="mt-1 max-w-60 whitespace-normal text-ink2" title={marketLabel(latent_reason)}>
                        <span className="mr-1 rounded-subtle border border-gold/45 bg-gold/15 px-1 text-ink1">
                          {latent_wave === "WAVE2" ? "二波重启" : "一浪潜伏"}
                        </span>
                        {marketLabel(latent_reason)}
                      </div>
                    )}
                    {hits.has(symbol.toUpperCase()) && (
                      <span className="mt-0.5 block w-fit rounded-subtle border border-gold/45 bg-gold/15 px-1 text-[10px] text-ink1 sm:ml-2 sm:inline">策略命中</span>
                    )}
                  </td>
                  <td><MarketChange value={pct_chg} digits={2} /></td>
                  <td>{number(amount_yi, 2)}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    {day || hidden ? (
                      <button className="desk-button" onClick={() => onQuickViewStock(symbol)}>{day ? "当日回放" : "看图"}</button>
                    ) : (
                      <div className="inline-flex gap-1">
                        <button className="desk-button !px-1" onClick={() => void handleAddWatchlist(symbol, name)}>+自选</button>
                        {latent_selected ? <LatentPlanButton symbol={symbol} name={name} /> :
                          <button className="desk-button !px-1" onClick={() => void handleAddBattlePlan(symbol, name)}>+计划</button>}
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function SubthemeDetailPane({ selected: p, day, trend, onBack }: {
  selected: Pulse; day: string; trend?: ApiUSSectorTrend; onBack: () => void;
}) {
  const reasons = p.signal_reasons.map((r) => marketLabel(r)).filter(Boolean);
  return (
    <div className="space-y-3 p-3 sm:p-4">
      <button type="button" className="desk-button lg:!hidden" onClick={onBack}><ArrowLeft size={13} /> 返回赛道列表</button>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h2 className="text-base font-semibold">{marketLabel(p.subtheme_name, "细分赛道")}</h2>
        <StageBadge stage={p.stage} />
        <time className="font-mono-num tabular-nums text-ink2">{p.trade_date}</time>
        <span className="font-mono-num tabular-nums">初动评分 <b className="text-base">{number(p.early_ignition_score, 1)}</b></span>
        <Link className="desk-button ml-auto" href={clusterScreenerHref(p.subtheme_code, day || undefined)}>策略选股核对 <ArrowUpRight size={13} /></Link>
      </header>
      {!!reasons.length && (
        <div className="flex flex-wrap gap-1.5 font-mono-num text-[11px] tabular-nums">
          {reasons.map((reason) => <span key={reason} className="rounded-subtle border border-hairline bg-subtle px-2 py-1">{reason}</span>)}
        </div>
      )}
      <Metrics p={p} />
      <UsComparison trend={trend} p={p} />
      <Members p={p} day={day} />
    </div>
  );
}
