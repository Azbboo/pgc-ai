"use client";

import { useEffect, useState } from "react";
import { FolderPlus, GitBranch, Layers, Network, TrendingUp } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type { EchelonResponse } from "@/types/terminal";
import { CapitalSankeyChart } from "./CapitalSankeyChart";
import { LadderFunnelMap } from "./LadderFunnelMap";
import { SafetySpaceMatrix } from "./SafetySpaceMatrix";
import { SectorTreemapChart } from "./SectorTreemapChart";
import { ChartSkeleton, PanelCardSkeleton } from "@/components/shared/SkeletonLoader";
import { TradingCalendarPicker } from "@/components/shared/TradingCalendarPicker";

function drvBadgeStyle(drvClass: string) {
  if (drvClass === "hard") return "border-up/40 bg-up/15 text-up";
  if (drvClass === "pos") return "border-gold/40 bg-gold/15 text-gold";
  if (drvClass === "meta") return "border-purpleWarn/40 bg-purpleWarn/15 text-purpleWarn";
  return "border-down/40 bg-down/15 text-down";
}

export function EchelonWorkspace() {
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const echelonMode = useTerminalStore((s) => s.echelonMode);
  const setEchelonMode = useTerminalStore((s) => s.setEchelonMode);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const setSopFields = useTerminalStore((s) => s.setSopFields);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const handleQuickPool = async (e: React.MouseEvent, symbol: string, name: string) => {
    e.stopPropagation();
    try {
      const updated = await api.addResearchPool(accessToken, [symbol], "连板梯队加入");
      setResearchPool(updated);
      const clean = symbol.toUpperCase();
      if (!sopPicks.includes(clean)) {
        setSopFields({ sopPicks: [...sopPicks, clean] });
      }
      pushToast({ title: `已加入「明日作战池」并完成 AI 评级：${name}`, tone: "success" });
    } catch (err) {
      pushToast({ title: "入池失败", description: String(err), tone: "danger" });
    }
  };

  const [data, setData] = useState<EchelonResponse | null>(null);
  const tradeDate = rollingDays[dayIdx]?.iso || "2026-11-27";

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    if (sp.get("tab") === "safety") {
      setEchelonMode("SAFETY");
    }
  }, [setEchelonMode]);

  useEffect(() => {
    let active = true;
    api
      .echelonBoardLadder(tradeDate)
      .then((res) => active && setData(res))
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [tradeDate]);

  return (
    <div className="mx-auto max-w-[1680px] space-y-3 p-3">
      {/* Compact Top Header with Institution-Grade Trading Calendar Picker */}
      <section className="panel-card flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-ink1">
            <GitBranch className="h-4 w-4 text-gold" />
            <span>连板梯队与主力资金流向（点击任意股票看 K 线）</span>
          </div>
          <TradingCalendarPicker align="left" />
        </div>

        <div className="flex items-center gap-1 rounded-md bg-subtle p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setEchelonMode("FUNNEL")}
            className={`rounded px-2.5 py-1 font-medium ${
              echelonMode === "FUNNEL" ? "bg-panel font-bold text-up" : "text-ink2 hover:text-ink1"
            }`}
          >
            晋级漏斗图谱
          </button>
          <button
            type="button"
            onClick={() => setEchelonMode("TODAY")}
            className={`rounded px-2.5 py-1 font-medium ${
              echelonMode === "TODAY" ? "bg-panel text-ink1" : "text-ink2 hover:text-ink1"
            }`}
          >
            卡片明细墙
          </button>
          <button
            type="button"
            onClick={() => setEchelonMode("EVO")}
            className={`rounded px-2.5 py-1 font-medium ${
              echelonMode === "EVO" ? "bg-panel text-ink1" : "text-ink2 hover:text-ink1"
            }`}
          >
            近 5 日晋级演化
          </button>
          <button
            type="button"
            onClick={() => setEchelonMode("SAFETY")}
            className={`rounded px-2.5 py-1 font-medium ${
              echelonMode === "SAFETY" ? "bg-panel font-bold text-gold" : "text-ink2 hover:text-ink1"
            }`}
          >
            十日安全空间
          </button>
        </div>
      </section>

      {echelonMode === "SAFETY" ? (
        <SafetySpaceMatrix tradeDate={tradeDate} />
      ) : !data ? (
        <div className="space-y-3">
          <PanelCardSkeleton cards={3} label="正在加载连板梯队与晋级图谱" />
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            <ChartSkeleton heightClass="h-[310px]" label="正在构建主力资金流向图" />
            <ChartSkeleton heightClass="h-[310px]" label="正在构建板块强弱热力图" />
          </div>
        </div>
      ) : echelonMode === "FUNNEL" ? (
        <LadderFunnelMap
          data={data}
          onSelectStock={(sym) =>
            selectStock(sym, true, {
              title: "连板梯队晋级图谱",
              items: data.ladder_tiers.flatMap((t) =>
                t.stocks.map((s) => ({
                  symbol: s.symbol,
                  name: s.name,
                  tag: `${t.tier_label} · ${s.theme_name}`,
                }))
              ),
            })
          }
          onQuickBattlePlan={handleQuickPool}
          onContextMenuStock={(e, sym, nm) => {
            e.preventDefault();
            openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: sym, name: nm });
          }}
        />
      ) : echelonMode === "TODAY" ? (
        <section className="space-y-2.5">
          {(data?.ladder_tiers ?? []).map((tier) => {
            const ladderQueue = {
              title: "今日连板梯队",
              items: (data?.ladder_tiers ?? []).flatMap((t) =>
                t.stocks.map((s) => ({
                  symbol: s.symbol,
                  name: s.name,
                  tag: `${t.tier_label} · ${s.theme_name}`,
                }))
              ),
            };
            return (
            <div key={tier.tier_label} className="panel-card p-3">
              <div className="mb-2 flex items-center justify-between text-xs">
                <span className="flex items-center gap-1.5 font-bold text-ink1">
                  <Layers className="h-3.5 w-3.5 text-optic" />
                  {tier.tier_label}
                </span>
                <span className="font-mono-num text-[11px] text-ink2">{tier.stocks.length} 只</span>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {tier.stocks.map((st) => (
                  <button
                    key={st.symbol}
                    type="button"
                    onClick={() => selectStock(st.symbol, true, ladderQueue)}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: st.symbol, name: st.name });
                    }}
                    className="subtle-card flex flex-col justify-between p-2.5 text-left transition-colors hover:border-optic/60"
                  >
                    <div>
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-1.5">
                          <span className="text-sm font-bold text-ink1">{st.name}</span>
                          <span className="font-mono-num text-[10px] text-ink2">
                            {st.symbol.split(".")[0]}
                          </span>
                        </div>
                        <span className={`font-mono-num text-xs font-bold ${st.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                          {fmtPct(st.pct_chg)}
                        </span>
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1 text-[10px]">
                        <span className={`rounded border px-1.5 py-0.5 font-semibold ${drvBadgeStyle(st.drv_class)}`}>
                          {st.drv_label}
                        </span>
                        <span className="rounded bg-panel px-1.5 py-0.5 text-ink2">{st.theme_name}</span>
                        {st.seal_time !== "—" && (
                          <span className="font-mono-num text-gold">封 {st.seal_time}</span>
                        )}
                      </div>
                    </div>
                    <div className="mt-1.5 flex items-center justify-between gap-2">
                      <p className="line-clamp-1 text-[11px] text-ink2">{st.note}</p>
                      <span
                        role="button"
                        tabIndex={0}
                        onClick={(e) => handleQuickPool(e, st.symbol, st.name)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") handleQuickPool(e as unknown as React.MouseEvent, st.symbol, st.name);
                        }}
                        className="flex shrink-0 items-center gap-0.5 rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-medium text-optic hover:bg-optic hover:text-slate-950"
                      >
                        <FolderPlus className="h-3 w-3" />
                        入池
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          );})}
        </section>
      ) : (
        <section className="panel-card p-3.5">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] text-left text-xs">
              <thead className="border-b border-hairline text-[11px] text-ink2">
                <tr>
                  <th className="pb-2 font-medium">标的 / 驱动属性</th>
                  <th className="pb-2 font-medium">所属题材</th>
                  {(data?.evo_dates ?? []).map((d) => (
                    <th key={d.iso} className="font-mono-num pb-2 text-center font-medium">
                      {d.mmdd}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-hairline">
                {(data?.evo_matrix ?? []).map((row) => (
                  <tr
                    key={row.symbol}
                    onClick={() =>
                      selectStock(row.symbol, true, {
                        title: "近5日晋级演化",
                        items: (data?.evo_matrix ?? []).map((r) => ({
                          symbol: r.symbol,
                          name: r.name,
                          tag: r.theme_name,
                        })),
                      })
                    }
                    onContextMenu={(e) => {
                      e.preventDefault();
                      openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: row.symbol, name: row.name });
                    }}
                    className="cursor-pointer hover:bg-subtle"
                  >
                    <td className="py-2 pr-3">
                      <span className="font-semibold text-ink1">{row.name}</span>
                      <span className="font-mono-num ml-1.5 text-[10px] text-ink2">
                        {row.symbol.split(".")[0]}
                      </span>
                      <span className={`ml-2 rounded border px-1.5 py-0.5 text-[10px] ${drvBadgeStyle(row.drv_class)}`}>
                        {row.drv_label}
                      </span>
                    </td>
                    <td className="py-2 text-ink2">{row.theme_name}</td>
                    {row.days.map((cell, idx) => {
                      const badge =
                        cell.board_count >= 2
                          ? "bg-up/20 text-up font-bold"
                          : cell.board_count === 1
                          ? "bg-gold/20 text-gold font-semibold"
                          : cell.status === "TREND"
                          ? "bg-optic/15 text-optic"
                          : cell.status === "BROKEN" || cell.status === "ELIMINATED"
                          ? "bg-down/15 text-down"
                          : "bg-subtle text-ink2";
                      const label =
                        cell.board_count > 0
                          ? `${cell.board_count}板`
                          : cell.status === "TREND"
                          ? "趋势核"
                          : cell.status === "BROKEN"
                          ? "炸板/断板"
                          : cell.status === "ELIMINATED"
                          ? "淘汰"
                          : "—";
                      return (
                        <td key={idx} className="py-2 text-center">
                          <span className={`font-mono-num inline-block rounded px-2 py-0.5 text-[11px] ${badge}`}>
                            {label}
                          </span>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {data && echelonMode !== "SAFETY" && (
        <section className="grid grid-cols-1 gap-3 lg:grid-cols-12">
          <div className="panel-card p-3.5 lg:col-span-6">
            <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-ink1">
              <Network className="h-3.5 w-3.5 text-optic" />
              主力资金流向图（资金来源 ➔ 核心主线 ➔ 前排龙头）
            </div>
            <CapitalSankeyChart
              sankey={data.sankey}
              opticTheme={opticTheme}
              onSelectSymbol={(sym) => selectStock(sym, true)}
            />
          </div>

          <div className="panel-card p-3.5 lg:col-span-6">
            <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-ink1">
              <TrendingUp className="h-3.5 w-3.5 text-up" />
              板块成交额 × 涨跌强弱热力图
            </div>
            <SectorTreemapChart
              treemap={data.treemap}
              opticTheme={opticTheme}
              onSelectSymbol={(sym) => selectStock(sym, true)}
            />
          </div>
        </section>
      )}
    </div>
  );
}
