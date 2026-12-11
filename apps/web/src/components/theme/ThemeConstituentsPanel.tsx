"use client";

import { useMemo, useState } from "react";
import { ArrowUpDown, ExternalLink, Plus, Star } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { SectorConstituentItem, SectorLevelKey } from "@/lib/sectorResonanceApi";
import type { QuickViewQueueContext } from "@/stores/useTerminalStore";

const TIER_FILTERS = ["全部", "前排领涨", "容量中军", "趋势低吸", "20cm弹性", "龙虎榜", "滞涨补涨"] as const;
type TierFilter = (typeof TIER_FILTERS)[number];
type SortField = "pct_chg" | "ret_5d_pct" | "mf_net_yi" | "amount_yi" | "vol_ratio_5d";

function roleBadgeTone(role: string): string {
  if (role === "前排领涨") return "border-up/40 bg-up/15 text-up";
  if (role === "容量中军") return "border-optic/40 bg-optic/15 text-optic";
  if (role === "20cm弹性") return "border-purpleWarn/40 bg-purpleWarn/15 text-purpleWarn";
  if (role === "趋势低吸") return "border-gold/40 bg-gold/15 text-gold";
  return "border-hairline bg-subtle text-ink2";
}

interface ThemeConstituentsPanelProps {
  sectorCode: string;
  sectorName: string;
  level: SectorLevelKey;
  items: SectorConstituentItem[];
  loading: boolean;
  onQuickViewStock: (symbol: string, queue: QuickViewQueueContext) => void;
  onAddWatchlist: (symbol: string, name: string) => void;
  onAddBattlePlan: (symbol: string, name: string) => void;
  onOpenInScreener: () => void;
  onContextMenu: (ctx: { x: number; y: number; symbol: string; name: string }) => void;
}

/** In-page constituent tier screener with quick-view K-line modal & one-click pool/watchlist actions. */
export function ThemeConstituentsPanel({
  sectorName,
  items,
  loading,
  onQuickViewStock,
  onAddWatchlist,
  onAddBattlePlan,
  onOpenInScreener,
  onContextMenu,
}: ThemeConstituentsPanelProps) {
  const [tier, setTier] = useState<TierFilter>("全部");
  const [sortBy, setSortBy] = useState<SortField>("pct_chg");
  const [asc, setAsc] = useState(false);

  const toggleSort = (col: SortField) => {
    if (sortBy === col) setAsc((prev) => !prev);
    else {
      setSortBy(col);
      setAsc(false);
    }
  };

  const tierCounts = useMemo(() => {
    const map: Record<string, number> = { 全部: items.length };
    for (const f of TIER_FILTERS.slice(1)) {
      map[f] = items.filter((it) => (it.tier_tags ?? []).includes(f) || it.role_tag === f).length;
    }
    return map;
  }, [items]);

  const filtered = useMemo(() => {
    const base =
      tier === "全部"
        ? items
        : items.filter((it) => (it.tier_tags ?? []).includes(tier) || it.role_tag === tier);
    return [...base].sort((a, b) => {
      const va = Number(a[sortBy] ?? 0);
      const vb = Number(b[sortBy] ?? 0);
      return asc ? va - vb : vb - va;
    });
  }, [items, tier, sortBy, asc]);

  const queue = useMemo<QuickViewQueueContext>(
    () => ({
      title: `${sectorName} · 成分股快览`,
      items: filtered.map((x) => ({
        symbol: x.symbol,
        name: x.name,
        tag: `${x.role_tag || "成分"} ${fmtPct(x.pct_chg)}`,
      })),
    }),
    [sectorName, filtered]
  );

  return (
    <section className="panel-card p-3">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-xs font-bold text-ink1">板块内梯队与成分筛选</span>
          {TIER_FILTERS.map((f) => {
            const cnt = tierCounts[f] ?? 0;
            const active = tier === f;
            return (
              <button
                key={f}
                type="button"
                onClick={() => setTier(f)}
                className={`rounded-full border px-2.5 py-0.5 text-[11px] transition-colors ${
                  active
                    ? "border-optic bg-optic font-semibold text-slate-950"
                    : "border-hairline bg-subtle text-ink2 hover:border-optic/50 hover:text-ink1"
                }`}
              >
                {f}
                <span className="font-mono-num ml-1 opacity-75">{cnt}</span>
              </button>
            );
          })}
        </div>

        <button
          type="button"
          onClick={onOpenInScreener}
          className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-1 text-[11px] font-medium text-optic hover:border-optic/60 hover:bg-optic/10"
        >
          带该板块进选股器深筛
          <ExternalLink className="h-3 w-3" />
        </button>
      </div>

      <div className="overflow-x-auto rounded-lg border border-hairline">
        <table className="w-full min-w-[740px] text-left text-[11.5px]">
          <thead className="border-b border-hairline bg-subtle text-[10.5px] text-ink2">
            <tr>
              <th className="px-2.5 py-2 font-medium">标的（点击原地看 K 线）</th>
              <th className="px-2 py-2 font-medium">梯队角色</th>
              <th className="px-2 py-2 text-right font-medium">
                <button type="button" onClick={() => toggleSort("pct_chg")} className="inline-flex items-center gap-0.5 hover:text-ink1">
                  今日涨跌 <ArrowUpDown className="h-2.5 w-2.5" />
                </button>
              </th>
              <th className="px-2 py-2 text-right font-medium">
                <button type="button" onClick={() => toggleSort("ret_5d_pct")} className="inline-flex items-center gap-0.5 hover:text-ink1">
                  5日涨幅 <ArrowUpDown className="h-2.5 w-2.5" />
                </button>
              </th>
              <th className="px-2 py-2 text-right font-medium">
                <button type="button" onClick={() => toggleSort("mf_net_yi")} className="inline-flex items-center gap-0.5 hover:text-ink1">
                  主力净流 <ArrowUpDown className="h-2.5 w-2.5" />
                </button>
              </th>
              <th className="px-2 py-2 text-right font-medium">
                <button type="button" onClick={() => toggleSort("amount_yi")} className="inline-flex items-center gap-0.5 hover:text-ink1">
                  成交额 <ArrowUpDown className="h-2.5 w-2.5" />
                </button>
              </th>
              <th className="px-2 py-2 text-right font-medium">
                <button type="button" onClick={() => toggleSort("vol_ratio_5d")} className="inline-flex items-center gap-0.5 hover:text-ink1">
                  5日量比 <ArrowUpDown className="h-2.5 w-2.5" />
                </button>
              </th>
              <th className="px-2.5 py-2 font-medium">核心定位与龙虎榜</th>
              <th className="px-2.5 py-2 text-right font-medium">快捷操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline/70">
            {loading && items.length === 0 ? (
              <tr>
                <td colSpan={9} className="py-10 text-center text-xs text-ink2">正在加载板块成分股与梯队角色...</td>
              </tr>
            ) : filtered.length === 0 ? (
              <tr>
                <td colSpan={9} className="py-10 text-center text-xs text-ink2">
                  当前「{tier}」筛选下暂无标的，可切回「全部」查看完整梯队。
                </td>
              </tr>
            ) : (
              filtered.map((s) => {
                const mf = Number(s.mf_net_yi ?? 0);
                return (
                  <tr
                    key={s.symbol}
                    onClick={() => onQuickViewStock(s.symbol, queue)}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      onContextMenu({ x: e.clientX, y: e.clientY, symbol: s.symbol, name: s.name });
                    }}
                    className="cursor-pointer transition-colors hover:bg-subtle/60"
                  >
                    <td className="whitespace-nowrap px-2.5 py-2">
                      <div className="flex items-center gap-1.5">
                        <span className="font-bold text-ink1 hover:text-optic">{s.name}</span>
                        {s.boards > 0 && (
                          <span className="rounded bg-up/15 px-1 py-0.5 text-[9.5px] font-bold text-up">
                            {s.boards}板
                          </span>
                        )}
                      </div>
                      <div className="font-mono-num text-[10px] text-ink2">
                        {s.code} · {fmtPrice(s.price)}
                      </div>
                    </td>
                    <td className="whitespace-nowrap px-2 py-2">
                      <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${roleBadgeTone(s.role_tag || "板块成员")}`}>
                        {s.role_tag || "板块成员"}
                      </span>
                    </td>
                    <td className={`font-mono-num px-2 py-2 text-right font-bold ${s.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                      {fmtPct(s.pct_chg)}
                    </td>
                    <td className={`font-mono-num px-2 py-2 text-right ${s.ret_5d_pct >= 0 ? "text-up" : "text-down"}`}>
                      {fmtPct(s.ret_5d_pct)}
                    </td>
                    <td className={`font-mono-num px-2 py-2 text-right font-semibold ${mf > 0 ? "text-up" : mf < 0 ? "text-down" : "text-ink2"}`}>
                      {Math.abs(mf) > 0.005 ? `${mf > 0 ? "+" : ""}${mf.toFixed(2)}亿` : "--"}
                    </td>
                    <td className="font-mono-num px-2 py-2 text-right text-ink1">{s.amount_yi.toFixed(1)}亿</td>
                    <td className="font-mono-num px-2 py-2 text-right text-gold">{s.vol_ratio_5d.toFixed(2)}x</td>
                    <td className="max-w-[230px] truncate px-2.5 py-2 text-[10.5px] text-ink2" title={s.note || s.industry}>
                      {s.is_lhb && (
                        <span className="mr-1 rounded bg-purpleWarn/15 px-1 py-0.5 text-[9.5px] font-semibold text-purpleWarn">
                          龙虎榜
                        </span>
                      )}
                      {s.note || s.industry}
                    </td>
                    <td className="whitespace-nowrap px-2.5 py-2 text-right" onClick={(e) => e.stopPropagation()}>
                      <div className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => onAddWatchlist(s.symbol, s.name)}
                          title="加入自选"
                          className="inline-flex items-center gap-0.5 rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:border-optic/60 hover:text-optic"
                        >
                          <Star className="h-2.5 w-2.5" />
                          自选
                        </button>
                        <button
                          type="button"
                          onClick={() => onAddBattlePlan(s.symbol, s.name)}
                          title="加入明日作战池"
                          className="inline-flex items-center gap-0.5 rounded border border-gold/40 bg-gold/10 px-1.5 py-0.5 text-[10px] font-medium text-gold hover:bg-gold/20"
                        >
                          <Plus className="h-2.5 w-2.5" />
                          计划
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
