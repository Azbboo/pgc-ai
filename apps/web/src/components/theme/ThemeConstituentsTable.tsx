"use client";

import { EmptyState } from "@/components/shared/EmptyState";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { ThemeTacticalLaunch } from "@/components/workstation/TacticalLaunch";
import { TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/useTerminalStore";
import type {
  StockContextMenuState,
  ThemeConstituentItem,
  ThemeRadarDetailPayload,
} from "@/types/terminal";

function roleBadgeStyle(role: string) {
  if (role === "前排领涨") return "bg-up/15 text-up border-up/40";
  if (role === "容量中军") return "bg-optic/15 text-optic border-optic/40";
  if (role === "强势助攻") return "bg-gold/15 text-gold border-gold/40";
  if (role === "炸板警示" || role === "午后跟风") return "bg-purpleWarn/15 text-purpleWarn border-purpleWarn/40";
  return "bg-subtle text-ink2 border-hairline";
}

interface ThemeConstituentsTableProps {
  detail: ThemeRadarDetailPayload | null;
  sortedConstituents: ThemeConstituentItem[];
  loadingDetail: boolean;
  cSortCol: "default" | "pctChg" | "amountYi" | "boards";
  cSortAsc: boolean;
  onToggleSort: (col: "pctChg" | "amountYi" | "boards") => void;
  onSelectStock: (symbol: string, jumpToWatch: boolean, queueCtx?: QuickViewQueueContext) => void;
  onOpenContextMenu: (ctx: StockContextMenuState) => void;
  onOpenDualCompare: (symbol: string) => void;
  onOpenDrill: (symbol: string) => void;
  onQuickPool: (symbol: string, name: string) => void;
}

export function ThemeConstituentsTable({
  detail,
  sortedConstituents,
  loadingDetail,
  cSortCol,
  cSortAsc,
  onToggleSort,
  onSelectStock,
  onOpenContextMenu,
  onOpenDualCompare,
  onOpenDrill,
  onQuickPool,
}: ThemeConstituentsTableProps) {
  const day = useSearchParams()?.get("day");
  return (
    <>
      {detail && ((detail.catalysts?.length ?? 0) > 0 || (detail.hot_stocks?.length ?? 0) > 0) && (
        <div className="shrink-0 space-y-1.5 border-b border-hairline bg-rail/80 px-3 py-2 text-[11px]">
          {(detail.catalysts?.length ?? 0) > 0 && (
            <div className="flex items-start gap-2">
              <span className="mt-0.5 shrink-0 rounded-subtle bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
                催化逻辑
              </span>
              <div className="min-w-0 flex-1 space-y-0.5">
                {detail.catalysts!.slice(0, 2).map((cat) => (
                  <div key={cat.news_id} className="truncate text-ink1" title={cat.summary || cat.title}>
                    <span className="font-mono-num mr-1.5 text-[10px] text-ink2">{cat.pub_time}</span>
                    <span className="font-medium">{cat.title}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
          {(detail.hot_stocks?.length ?? 0) > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="shrink-0 text-[10px] font-semibold text-ink2">
                板块人气聚焦（{detail.hot_count ?? 0}只
                {(detail.crowded_count ?? 0) > 0 ? ` · ${detail.crowded_count}只高拥挤预警` : ""}）：
              </span>
              {detail.hot_stocks!.map((hs) => (
                <button
                  key={hs.symbol}
                  type="button"
                  onClick={() =>
                    onSelectStock(hs.symbol, true, {
                      title: `${detail.theme_name} 人气焦点`,
                      items: detail.hot_stocks!.map((x) => ({
                        symbol: x.symbol,
                        name: x.name,
                        tag: `#${x.rank_num} ${x.signal_label}`,
                      })),
                    })
                  }
                  onContextMenu={(e) => {
                    e.preventDefault();
                    onOpenContextMenu({ x: e.clientX, y: e.clientY, symbol: hs.symbol, name: hs.name });
                  }}
                  className={`inline-flex items-center gap-1 rounded-subtle border px-1.5 py-0.5 text-[10px] font-medium transition-colors hover:border-optic ${
                    hs.signal_tone === "warn"
                      ? "border-purpleWarn/50 bg-purpleWarn/10 text-purpleWarn"
                      : hs.signal_tone === "up"
                      ? "border-up/40 bg-up/10 text-up"
                      : "border-hairline bg-panel text-ink1"
                  }`}
                >
                  <span className="font-mono-num">#{hs.rank_num}</span>
                  <span>{hs.name}</span>
                  <span className="opacity-80">· {hs.signal_label}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-3">
        <div className="mb-2 flex items-center justify-between text-xs">
          <span className="font-bold text-ink1">
            板块真实成分股阵型（前排领涨 · 容量中军 · 强势助攻 · 炸板警示）
          </span>
          <span className="font-mono-num text-[11px] text-ink2">
            展示前 {detail?.constituents.length ?? 0} 只核心标的
          </span>
        </div>

        <div className="flex-1 overflow-auto rounded-subtle border border-hairline bg-panel">
          <table className="w-full min-w-[640px] text-left text-xs">
            <thead className="sticky top-0 z-10 border-b border-hairline bg-rail text-[11px] text-ink2">
              <tr>
                <th className="px-3 py-2 font-medium">阵型定位</th>
                <th className="px-3 py-2 font-medium">股票名称 / 代码</th>
                <th className="px-3 py-2 text-right font-medium">
                  <button
                    type="button"
                    onClick={() => onToggleSort("pctChg")}
                    className={`inline-flex items-center justify-end gap-1 transition-colors hover:text-ink1 ${
                      cSortCol === "pctChg" ? "font-bold text-optic" : ""
                    }`}
                  >
                    现价 / 涨幅
                    {cSortCol === "pctChg" ? (
                      cSortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                    ) : (
                      <ArrowUpDown className="h-3 w-3 opacity-45" />
                    )}
                  </button>
                </th>
                <th className="px-3 py-2 text-right font-medium">
                  <button
                    type="button"
                    onClick={() => onToggleSort("amountYi")}
                    className={`inline-flex items-center justify-end gap-1 transition-colors hover:text-ink1 ${
                      cSortCol === "amountYi" ? "font-bold text-optic" : ""
                    }`}
                  >
                    成交额
                    {cSortCol === "amountYi" ? (
                      cSortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                    ) : (
                      <ArrowUpDown className="h-3 w-3 opacity-45" />
                    )}
                  </button>
                </th>
                <th className="px-3 py-2 text-right font-medium">
                  <button
                    type="button"
                    onClick={() => onToggleSort("boards")}
                    className={`inline-flex items-center justify-end gap-1 transition-colors hover:text-ink1 ${
                      cSortCol === "boards" ? "font-bold text-optic" : ""
                    }`}
                  >
                    连板 / 首封 / 封单
                    {cSortCol === "boards" ? (
                      cSortAsc ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                    ) : (
                      <ArrowUpDown className="h-3 w-3 opacity-45" />
                    )}
                  </button>
                </th>
                <th className="px-3 py-2 text-right font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline">
              {loadingDetail && sortedConstituents.length === 0 ? (
                <tr>
                  <td colSpan={6} className="p-2">
                    <TableRowsSkeleton rows={5} cols={5} compact />
                  </td>
                </tr>
              ) : !detail || sortedConstituents.length === 0 ? (
                <tr>
                  <td colSpan={6}>
                    <EmptyState title="暂无成分股" />
                  </td>
                </tr>
              ) : (
                sortedConstituents.map((c) => {
                  const constituentQueue: QuickViewQueueContext = {
                    title: `${detail.theme_name} 成分股阵型`,
                    items: sortedConstituents.map((x) => ({
                      symbol: x.symbol,
                      name: x.name,
                      tag: x.boards > 0 ? `${x.boards}板 · ${x.roleGroup}` : x.roleGroup,
                    })),
                  };
                  return (
                    <tr
                      key={c.symbol}
                      onContextMenu={(e) => {
                        e.preventDefault();
                        onOpenContextMenu({ x: e.clientX, y: e.clientY, symbol: c.symbol, name: c.name });
                      }}
                      className="group transition-colors duration-150 hover:bg-subtle/60"
                    >
                      <td className="px-3 py-2">
                        <span className={`rounded-subtle border px-1.5 py-0.5 text-[10px] font-semibold ${roleBadgeStyle(c.roleGroup)}`}>
                          {c.roleGroup}
                        </span>
                      </td>
                      <td className="px-3 py-2">
                        <button
                          type="button"
                          onClick={() => onSelectStock(c.symbol, true, constituentQueue)}
                          className="font-bold text-ink1 hover:text-optic"
                        >
                          {c.name}
                        </button>
                        <span className="font-mono-num ml-1.5 text-[10px] text-ink2">{c.code}</span>
                      </td>
                      <td className="font-mono-num px-3 py-2 text-right">
                        <span className="mr-1.5 font-semibold text-ink1">{fmtPrice(c.price)}</span>
                        <span className={c.pctChg >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                          {fmtPct(c.pctChg)}
                        </span>
                      </td>
                      <td className="font-mono-num px-3 py-2 text-right text-ink2">
                        {c.amountYi == null ? "—" : c.amountYi.toFixed(1) + "亿"}
                      </td>
                      <td className="font-mono-num px-3 py-2 text-right text-[11px]">
                        {c.boards > 0 ? (
                          <span className="font-semibold text-up">
                            {c.boards}板 · {c.firstTime || "—"} · 封{c.fdAmountYi == null ? "—" : c.fdAmountYi.toFixed(1) + "亿"}
                          </span>
                        ) : c.isBreak ? (
                          <span className="text-purpleWarn">盘中炸板</span>
                        ) : (
                          <span className="text-ink2">—</span>
                        )}
                      </td>
                      <td className="px-3 py-2 text-right">
                        <div className="flex items-center justify-end gap-1">
                          {!day && <ThemeTacticalLaunch symbol={c.symbol} price={c.price} />}
                          <button
                            type="button"
                            onClick={() => onOpenDualCompare(c.symbol)}
                            className="rounded-subtle border border-hairline bg-subtle/80 px-1.5 py-0.5 text-[10px] text-ink2 opacity-0 transition-opacity duration-150 hover:border-optic/60 hover:text-optic group-hover:opacity-100"
                          >
                            对比
                          </button>
                          <button
                            type="button"
                            onClick={() => onOpenDrill(c.symbol)}
                            className="rounded-subtle border border-hairline bg-subtle/80 px-1.5 py-0.5 text-[10px] text-ink2 opacity-0 transition-opacity duration-150 hover:border-gold/60 hover:text-gold group-hover:opacity-100"
                          >
                            练盘
                          </button>
                          <button
                            type="button"
                            onClick={() => onSelectStock(c.symbol, true, constituentQueue)}
                            className="rounded-subtle border border-hairline bg-subtle px-2 py-0.5 text-[11px] text-ink1 hover:border-optic"
                          >
                            看K线
                          </button>
                          <button
                            type="button"
                            onClick={() => onQuickPool(c.symbol, c.name)}
                            className="rounded-subtle bg-optic/15 px-2 py-0.5 text-[11px] text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                          >
                            +入池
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
      </div>
    </>
  );
}
