"use client";

import { useState } from "react";
import { Compass, Plus, X } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { SectorConstituentItem, SectorConstituentsPayload } from "@/lib/sectorResonanceApi";
import type { QuickViewQueueContext } from "@/stores/useTerminalStore";

interface SectorDrilldownBarProps {
  payload: SectorConstituentsPayload | null;
  loading: boolean;
  strategyMatchCount: number;
  inPoolSet: Set<string>;
  analyzing: boolean;
  onClear: () => void;
  onSelectStock: (symbol: string, queue: QuickViewQueueContext) => void;
  onAddBattlePlan: (symbols: string[], label: string) => void;
}

export function SectorDrilldownBar({
  payload,
  loading,
  strategyMatchCount,
  inPoolSet,
  analyzing,
  onClear,
  onSelectStock,
  onAddBattlePlan,
}: SectorDrilldownBarProps) {
  const [expandedMembers, setExpandedMembers] = useState(true);

  if (!payload && !loading) return null;

  const members: SectorConstituentItem[] = payload?.items ?? [];
  const queue: QuickViewQueueContext = {
    title: payload ? `${payload.sector_name}领涨成分` : "板块下钻",
    items: members.map((m) => ({
      symbol: m.symbol,
      name: m.name,
      tag: `${m.boards > 0 ? `${m.boards}板 · ` : ""}${fmtPct(m.pct_chg)}`,
    })),
  };

  return (
    <div className="shrink-0 border-b border-optic/35 bg-optic/5 px-3.5 py-2 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Compass className="h-3.5 w-3.5 text-optic" />
          <span className="font-bold text-ink1">
            板块下钻：{payload?.sector_name ?? "加载中…"}
          </span>
          {payload && (
            <>
              <span className="font-mono-num tabular-nums rounded bg-subtle px-1.5 py-0.5 text-[10.5px] text-ink2">
                共 {payload.member_count} 只成分
              </span>
              <span className="font-mono-num tabular-nums rounded bg-optic/15 px-1.5 py-0.5 text-[10.5px] font-semibold text-optic">
                当前策略命中 {strategyMatchCount} 只
              </span>
            </>
          )}
        </div>

        <div className="flex items-center gap-2 text-[11px]">
          {members.length > 0 && (
            <button
              type="button"
              onClick={() => setExpandedMembers((v) => !v)}
              className="rounded border border-hairline bg-panel px-2 py-0.5 text-ink1 hover:border-optic/60"
            >
              {expandedMembers ? "收起板块领涨成分" : `展开板块领涨成分 (${members.length})`}
            </button>
          )}
          <button
            type="button"
            onClick={onClear}
            className="flex items-center gap-1 rounded border border-hairline bg-panel px-2 py-0.5 text-ink2 hover:border-up/50 hover:text-ink1"
          >
            <X className="h-3 w-3" />
            清除板块筛选
          </button>
        </div>
      </div>

      {expandedMembers && members.length > 0 && (
        <div className="mt-2 max-h-[210px] overflow-auto rounded-lg border border-hairline bg-panel">
          <table className="w-full text-left text-[11px]">
            <thead className="sticky top-0 border-b border-hairline bg-subtle/80 text-[10px] text-ink2">
              <tr>
                <th className="px-2.5 py-1.5">标的</th>
                <th className="px-2 py-1.5">细分方向</th>
                <th className="px-2 py-1.5 text-right">现价</th>
                <th className="px-2 py-1.5 text-right">今日涨跌</th>
                <th className="px-2 py-1.5 text-right">5日涨幅</th>
                <th className="px-2 py-1.5 text-right">量比</th>
                <th className="px-2 py-1.5 text-right">成交额</th>
                <th className="px-2 py-1.5 text-right">股息率</th>
                <th className="px-2.5 py-1.5 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/50">
              {members.slice(0, 20).map((m) => {
                const inPool = inPoolSet.has(m.symbol);
                return (
                  <tr
                    key={m.symbol}
                    onClick={() => onSelectStock(m.symbol, queue)}
                    className="cursor-pointer transition-colors hover:bg-subtle/60"
                  >
                    <td className="px-2.5 py-1.5">
                      <span className="font-semibold text-ink1">{m.name}</span>
                      <span className="font-mono-num tabular-nums ml-1 text-[10px] text-ink2">{m.code}</span>
                      {m.boards > 0 && (
                        <span className="font-mono-num tabular-nums ml-1 rounded bg-up/15 px-1 text-[9.5px] font-bold text-up">
                          {m.boards}板
                        </span>
                      )}
                    </td>
                    <td className="px-2 py-1.5 text-ink2">{m.industry || "--"}</td>
                    <td className="font-mono-num tabular-nums px-2 py-1.5 text-right text-ink1">
                      {fmtPrice(m.price)}
                    </td>
                    <td
                      className={`font-mono-num tabular-nums px-2 py-1.5 text-right font-semibold ${
                        m.pct_chg > 0 ? "text-up" : m.pct_chg < 0 ? "text-down" : "text-ink2"
                      }`}
                    >
                      {fmtPct(m.pct_chg)}
                    </td>
                    <td
                      className={`font-mono-num tabular-nums px-2 py-1.5 text-right ${
                        m.ret_5d_pct > 0 ? "text-up" : m.ret_5d_pct < 0 ? "text-down" : "text-ink2"
                      }`}
                    >
                      {fmtPct(m.ret_5d_pct)}
                    </td>
                    <td className="font-mono-num tabular-nums px-2 py-1.5 text-right text-gold">
                      {m.vol_ratio_5d.toFixed(2)}x
                    </td>
                    <td className="font-mono-num tabular-nums px-2 py-1.5 text-right text-ink1">
                      {m.amount_yi.toFixed(1)}亿
                    </td>
                    <td className="font-mono-num tabular-nums px-2 py-1.5 text-right text-ink2">
                      {m.dv_ratio > 0 ? `${m.dv_ratio.toFixed(2)}%` : "--"}
                    </td>
                    <td
                      className="px-2.5 py-1.5 text-right"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        type="button"
                        disabled={analyzing || inPool}
                        onClick={() =>
                          onAddBattlePlan([m.symbol], `${payload?.sector_name ?? "板块"}下钻`)
                        }
                        className={`inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                          inPool
                            ? "bg-subtle text-ink2"
                            : "border border-optic/40 bg-optic/15 text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                        }`}
                      >
                        <Plus className="h-2.5 w-2.5" />
                        {inPool ? "已在池" : "入池"}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
