"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import type { ApiSelectionRef } from "@pgc-ai/api-contract";
import { discoveryFilters } from "@/lib/decisionSource";
import { usePeers } from "./usePeers";
import { PeerHistory } from "./PeerHistory";
import { readTheme, researchHref, replayStock, withFilters } from "./discoveryRoute";
import { replayHref } from "@/components/replay/model";
import { ThemeTacticalLaunch } from "@/components/workstation/TacticalLaunch";

import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, ExternalLink, Plus, Star } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { SectorConstituentItem as Stock, SectorLevelKey } from "@/lib/sectorResonanceApi";
import type { QuickViewQueueContext } from "@/stores/useTerminalStore";
import { roleLabel, signedFlow, sortStocks, stockMeasure, tone, type StockSortKey } from "./themeDiscovery";

const TIERS = ["已载入", "前排领涨", "容量中军", "趋势低吸", "20cm弹性", "龙虎榜", "滞涨补涨"];
const MEASURES: [StockSortKey, string][] = [
  ["pct_chg", "当日涨跌"],
  ["ret_5d_pct", "5日涨幅"],
  ["amount_yi", "成交额"],
  ["mf_net_yi", "主力净流"],
  ["vol_ratio_5d", "5日量比"],
  ["boards", "连板"],
];

function valueCell(s: Stock, key: StockSortKey) {
  const v = stockMeasure(s, key);
  if (v == null) return <span className="text-ink2">—</span>;
  if (key === "amount_yi") return fmtPrice(v, 1) + "亿";
  if (key === "vol_ratio_5d") return fmtPrice(v) + "倍";
  if (key === "boards") return v ? v + "板" : "—";
  return <span className={tone(v)}>{key === "mf_net_yi" ? signedFlow(v) : fmtPct(v)}</span>;
}

interface ThemeConstituentsPanelProps {
  sectorCode: string;
  tradeDate: string;
  historical: boolean;
  sectorName: string;
  level: SectorLevelKey;
  items: Stock[];
  loading: boolean;
  total?: number;
  eligible?: number;
  hasMore: boolean;
  fetchingMore: boolean;
  onMore: () => void;
  onQuickViewStock: (symbol: string, queue: QuickViewQueueContext) => void;
  onAddWatchlist: (symbol: string, name: string) => void;
  onAddBattlePlan: (symbol: string, name: string, selection: ApiSelectionRef) => void;
  onOpenInScreener: () => void;
  onContextMenu: (ctx: { x: number; y: number; symbol: string; name: string }) => void;
}

export function ThemeConstituentsPanel({
  sectorName,
  sectorCode,
  level,
  tradeDate,
  historical,
  items,
  loading,
  total,
  eligible,
  hasMore,
  fetchingMore,
  onMore,
  onQuickViewStock,
  onAddWatchlist,
  onAddBattlePlan,
  onOpenInScreener,
  onContextMenu,
}: ThemeConstituentsPanelProps) {
  const params = useSearchParams();
  const { horizon, stamp } = readTheme(params);
  const [overlay, setOverlay] = useState(false);
  const restored = params.get("sector") === sectorCode && params.get("level") === level;
  const [tier, setTier] = useState(restored ? (TIERS[Number(params.get("tier"))] ?? TIERS[0]) : TIERS[0]);
  const [sortBy, setSortBy] = useState<StockSortKey>(
    restored ? (MEASURES.find(([key]) => key === params.get("metric"))?.[0] ?? "pct_chg") : "pct_chg"
  );
  const [asc, setAsc] = useState(restored && params.get("order") === "asc");
  const [search, setSearch] = useState("");
  const {
    picked,
    compared,
    pick,
    clear,
    loading: resolving,
    incomplete,
    retry,
  } = usePeers(sectorCode, level, tradeDate, items);
  const filters = {
    ...discoveryFilters("theme", params),
    metric: sortBy,
    order: asc ? "asc" : "desc",
    tier: String(TIERS.indexOf(tier)),
  };
  function selection(symbol: string): ApiSelectionRef {
    const keep = !incomplete && picked.length > 1 && picked.includes(symbol);
    return {
      source: "theme",
      day: tradeDate,
      sector: sectorCode,
      level,
      compared: keep ? picked : [],
      filters,
    };
  }
  function study(s: Stock) {
    const reason = [sectorName, roleLabel(s.role_tag), s.note].filter(Boolean).join(" · ");
    return withFilters(researchHref("theme", s.symbol, tradeDate, reason, sectorCode, level, params), {
      ...filters,
      peers: selection(s.symbol).compared?.join(","),
      cutoff: historical ? 1 : null,
    });
  }
  const matching = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter(
      (s) => !q || [s.symbol, s.name, s.industry].some((v) => v?.toLowerCase().includes(q))
    );
  }, [items, search]);
  const buckets = useMemo(
    () =>
      TIERS.map((id, index) => ({
        id,
        rows: !index ? matching : matching.filter((s) => s.tier_tags?.includes(id) || s.role_tag === id),
      })),
    [matching]
  );
  const rows = useMemo(
    () => sortStocks(buckets.find((bucket) => bucket.id === tier)?.rows ?? [], sortBy, asc),
    [buckets, tier, sortBy, asc]
  );
  const queue = useMemo<QuickViewQueueContext>(
    () => ({
      title: sectorName + " · 成分股快览",
      items: rows.map((x) => ({
        symbol: x.symbol,
        name: x.name,
        tag: roleLabel(x.role_tag) + " " + fmtPct(x.pct_chg),
      })),
    }),
    [sectorName, rows]
  );
  const more = hasMore && (
    <button
      type="button"
      disabled={fetchingMore}
      onClick={onMore}
      className="rounded bg-optic/10 px-2 py-1.5 text-[11px] text-optic"
    >
      {fetchingMore ? "加载中…" : "加载更多成分股"}
    </button>
  );

  return (
    <section id="theme-stocks" aria-label="板块成分股" className="pgc-surface bg-panel p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-sm font-semibold">板块成分股</h2>
          <span className="font-mono-num text-[11px] text-ink2" aria-live="polite">
            {total != null && `名录 ${total} · `}
            {eligible != null && `有行情 ${eligible} · `}已载入 {items.length} 只
          </span>
          {more}
        </div>
        <div className="flex min-w-0 items-center gap-2">
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="h-8 w-40 rounded-md border border-hairline bg-subtle px-2 text-xs placeholder:text-ink2 focus:border-optic focus:outline-none"
            aria-label="搜索已载入成分股"
            placeholder="简称、代码或行业"
          />
          <button
            type="button"
            onClick={onOpenInScreener}
            className="inline-flex h-8 shrink-0 items-center gap-1 text-xs text-optic hover:underline"
          >
            在选股器中查看 <ExternalLink size={12} />
          </button>
        </div>
      </div>
      <div className="my-2 flex min-w-0 gap-1.5 overflow-x-auto pb-0.5">
        {buckets.map(({ id, rows: matches }) => (
          <button
            key={id}
            type="button"
            aria-pressed={tier === id}
            onClick={() => setTier(id)}
            className="h-7 shrink-0 rounded-md bg-subtle px-2 text-[11px] text-ink2 hover:text-ink1 aria-pressed:bg-optic/15 aria-pressed:text-optic"
          >
            {id === TIERS[0] && !search && items.length && items.length === eligible
              ? "全部有行情"
              : roleLabel(id)}
            <span className="font-mono-num ml-1 opacity-80">{matches.length}</span>
          </button>
        ))}
      </div>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-1 text-[11px] text-ink2">
        <span>仅筛选已载入个股，角色可重叠。勾选 2 至 4 只进行对比。</span>
        {compared.length > 1 && !incomplete && (
          <button
            className="desk-button !text-optic"
            type="button"
            aria-expanded={overlay}
            onClick={() => setOverlay((v) => !v)}
          >
            {overlay ? "收起走势与事件" : "走势与事件"}
          </button>
        )}
        {compared.length > 1 && (
          <Link
            className="desk-button replay-entry"
            href={
              replayHref(
                compared.map((s) => s.symbol),
                tradeDate,
                compared[0].symbol,
                1
              ) + (historical ? "&cutoff=1" : "")
            }
          >
            回放所选
          </Link>
        )}
        {incomplete && (
          <span role="status" className="text-gold">
            {resolving ? "正在核对所选股票…" : "部分对比股当日无可用记录"}
            {retry && (
              <button type="button" className="ml-2 text-optic" onClick={retry}>
                重试
              </button>
            )}
          </span>
        )}
        {picked.length > 0 && (
          <button type="button" onClick={clear} className="text-optic">
            清空对比（{picked.length}）
          </button>
        )}
      </div>
      {overlay && compared.length > 1 && !incomplete && (
        <PeerHistory
          level={level}
          sector={sectorCode}
          day={tradeDate}
          stocks={compared}
          horizon={horizon}
          stamp={stamp}
        />
      )}
      {!!compared.length && (
        <div className="mb-2 overflow-x-auto rounded-xl bg-optic/[0.065] px-1 py-1.5">
          <table
            aria-label="同板块个股对比"
            className="font-mono-num w-full whitespace-nowrap text-right text-xs"
          >
            <thead>
              <tr>
                <th className="px-2 py-2 text-left text-ink2">对比</th>
                {compared.map((s) => (
                  <th key={s.symbol} className="px-2 py-2">
                    <button
                      data-preview-symbol={s.symbol}
                      data-stock-name={s.name}
                      data-preview-day={historical ? tradeDate : undefined}
                      className="hover:text-optic"
                      type="button"
                      onClick={() =>
                        onQuickViewStock(s.symbol, {
                          title: sectorName + " · 对比",
                          items: compared.map((x) => ({
                            symbol: x.symbol,
                            name: x.name,
                            tag: roleLabel(x.role_tag),
                          })),
                        })
                      }
                    >
                      {s.name}
                    </button>
                    <button
                      type="button"
                      aria-label={"移除" + s.name}
                      onClick={() => pick(s.symbol)}
                      className="ml-2 text-ink2 hover:text-optic"
                    >
                      ×
                    </button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <th className="px-2 py-1 text-left font-normal text-ink2">主要角色</th>
                {compared.map((s) => (
                  <td key={s.symbol} className="px-2 py-1">
                    {roleLabel(s.role_tag)}
                  </td>
                ))}
              </tr>
              {MEASURES.map(([key, name]) => (
                <tr key={key} className="even:bg-panel/40">
                  <th className="px-2 py-1 text-left font-normal text-ink2">{name}</th>
                  {compared.map((s) => (
                    <td key={s.symbol} className="px-2 py-1">
                      {valueCell(s, key)}
                    </td>
                  ))}
                </tr>
              ))}
              <tr>
                <th className="px-2 py-1 text-left font-normal text-ink2">核对依据</th>
                {compared.map((s) => (
                  <td key={s.symbol} className="px-1.5 pt-1 font-sans">
                    <Link className="desk-button !text-optic" aria-label={"研究" + s.name} href={study(s)}>
                      {historical ? "当日研究" : "研究"}
                      <ExternalLink size={11} />
                    </Link>
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      )}
      {!rows.length ? (
        <div className="py-10 text-center text-xs text-ink2">
          {loading ? (
            "正在加载板块成分股…"
          ) : !items.length ? (
            "暂无成分股行情"
          ) : (
            <button
              type="button"
              onClick={() => {
                setTier(TIERS[0]);
                setSearch("");
              }}
              className="text-optic"
            >
              已载入个股中暂无匹配，清除筛选
            </button>
          )}
        </div>
      ) : (
        <div className="max-h-[62dvh] overflow-auto rounded-md border border-hairline">
          <table aria-label="成分股筛选结果" className="w-full whitespace-nowrap text-left text-xs">
            <thead className="sticky top-0 z-10 bg-subtle text-[11px] text-ink2">
              <tr>
                <th className="sticky left-0 bg-subtle px-2 py-2 font-medium">对比 · 股票</th>
                {MEASURES.map(([key, name]) => {
                  const SortIcon = key === sortBy ? (asc ? ArrowUp : ArrowDown) : ArrowUpDown;
                  return (
                    <th
                      key={key}
                      className="px-2 py-2 text-right font-medium"
                      aria-sort={key === sortBy ? (asc ? "ascending" : "descending") : "none"}
                    >
                      <button
                        type="button"
                        onClick={() => {
                          setSortBy(key);
                          setAsc(key === sortBy && !asc);
                        }}
                        className={`inline-flex items-center gap-0.5 hover:text-ink1 ${key === sortBy ? "text-optic" : ""}`}
                      >
                        {name}
                        <SortIcon size={11} />
                      </button>
                    </th>
                  );
                })}
                <th className="px-2 font-medium">主要角色与依据</th>
                <th className="px-2 text-right font-medium">快捷操作</th>
              </tr>
            </thead>
            <tbody data-preview-list={sectorName}>
              {rows.map((s) => (
                <tr
                  key={s.symbol}
                  data-preview-symbol={s.symbol}
                  data-stock-name={s.name}
                  data-stock-tag={roleLabel(s.role_tag)}
                  data-preview-day={historical ? tradeDate : undefined}
                  onClick={() => onQuickViewStock(s.symbol, queue)}
                  onContextMenu={(e) => {
                    if (historical) return;
                    e.preventDefault();
                    onContextMenu({ x: e.clientX, y: e.clientY, symbol: s.symbol, name: s.name });
                  }}
                  className="group cursor-pointer transition-colors hover:bg-subtle"
                >
                  <td className="sticky left-0 bg-panel px-2 py-1.5 group-hover:bg-subtle">
                    <div className="flex items-center gap-1">
                      <label
                        className="grid h-8 w-6 cursor-pointer place-items-center"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <input
                          type="checkbox"
                          aria-label={"对比" + s.name}
                          checked={picked.includes(s.symbol)}
                          disabled={picked.length >= 4 && !picked.includes(s.symbol)}
                          onChange={() => pick(s.symbol)}
                          className="h-3.5 w-3.5 accent-optic"
                        />
                      </label>
                      <button type="button" data-preview-target className="text-left">
                        <span className="font-semibold hover:text-optic">{s.name}</span>
                        <span className="font-mono-num block text-[10px] text-ink2">
                          {s.code} · {fmtPrice(s.price)}
                        </span>
                      </button>
                    </div>
                  </td>
                  {MEASURES.map(([key]) => (
                    <td key={key} className="font-mono-num px-2 py-1.5 text-right">
                      {valueCell(s, key)}
                    </td>
                  ))}
                  <td
                    className="max-w-[178px] truncate px-2 py-1 text-[11px] text-ink2"
                    title={s.note || s.industry}
                  >
                    <div className="text-ink1">
                      {roleLabel(s.role_tag)}
                      {s.is_lhb && s.role_tag !== "龙虎榜" && " · 龙虎榜"}
                    </div>
                    {s.note || s.industry}
                  </td>
                  <td className="px-2 text-right" onClick={(e) => e.stopPropagation()}>
                    <div className="inline-flex gap-1">
                      {historical ? (
                        <>
                          <Link className="desk-button text-optic" href={replayStock(s.symbol, tradeDate)}>
                            当日回放
                          </Link>
                          <Link className="desk-button text-optic" href={study(s)}>
                            当日研究
                          </Link>
                        </>
                      ) : (
                        <>
                          <Link className="desk-button text-optic" title={"研究" + s.name} href={study(s)}>
                            研究
                          </Link>
                          <ThemeTacticalLaunch symbol={s.symbol} price={s.price} />
                          <button
                            type="button"
                            onClick={() => onAddWatchlist(s.symbol, s.name)}
                            title="加入自选"
                            className="inline-flex h-7 items-center gap-1 rounded bg-subtle px-1.5 text-[11px] text-ink2 hover:text-optic"
                          >
                            <Star size={12} />
                            自选
                          </button>
                          <button
                            type="button"
                            onClick={() => onAddBattlePlan(s.symbol, s.name, selection(s.symbol))}
                            title="加入明日作战池"
                            className="inline-flex h-7 items-center gap-1 rounded bg-gold/10 px-1.5 text-[11px] text-gold hover:bg-gold/20"
                          >
                            <Plus size={12} />
                            计划
                          </button>
                        </>
                      )}
                    </div>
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
