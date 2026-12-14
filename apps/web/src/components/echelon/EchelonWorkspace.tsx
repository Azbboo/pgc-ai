"use client";

import { useEffect, useState } from "react";
import { Layers, Network, TrendingUp } from "lucide-react";
import { api } from "@/lib/api";
import { persistSopPicks } from "@/lib/sopSync";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { MarketSubnav } from "@/components/theme/MarketSubnav";
import { LadderStockTile, useLadderTactical, type LadderActions } from "./LadderStockTile";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type { EchelonResponse } from "@/types/terminal";
import { CapitalSankeyChart } from "./CapitalSankeyChart";
import { LadderFunnelMap } from "./LadderFunnelMap";
import { SafetySpaceMatrix } from "./SafetySpaceMatrix";
import { SectorTreemapChart } from "./SectorTreemapChart";
import { ChartSkeleton, PanelCardSkeleton } from "@/components/shared/SkeletonLoader";
import { TradingCalendarPicker } from "@/components/shared/TradingCalendarPicker";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";

const ECHELON_TABS: UnderlineTabItem<"FUNNEL" | "TODAY" | "EVO" | "SAFETY">[] = [
  { key: "FUNNEL", label: "晋级漏斗", tone: "up" },
  { key: "TODAY", label: "连板明细", tone: "optic" },
  { key: "EVO", label: "五日晋级", tone: "optic" },
  { key: "SAFETY", label: "异动推演", tone: "gold" },
];

function drvBadgeStyle(drvClass: string) {
  if (drvClass === "hard") return "border-up/40 bg-up/15 text-up";
  if (drvClass === "pos") return "border-gold/40 bg-gold/15 text-gold";
  if (drvClass === "meta") return "border-purpleWarn/40 bg-purpleWarn/15 text-purpleWarn";
  return "border-hairline text-ink2";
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
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const handleQuickPool = async (e: React.MouseEvent, symbol: string, name: string) => {
    e.stopPropagation();
    if (!accessToken) {
      openGuestAuthGate("登录后可将连板梯队标的加入研选作战池并云端同步");
      return;
    }
    try {
      const updated = await api.addResearchPool(accessToken, [symbol], "连板梯队加入");
      if (useAuthStore.getState().accessToken !== accessToken) return;
      setResearchPool(updated);
      const clean = symbol.toUpperCase();
      if (!sopPicks.includes(clean)) {
        if (!(await persistSopPicks(accessToken, [clean]))) {
          pushToast({ title: "观察池已更新，明日观察未能保存，请重试", tone: "warn" });
          return;
        }
      }
      pushToast({ title: `已加入明日观察 · ${name}`, tone: "success" });
    } catch {
      pushToast({ title: "入池失败，请稍后重试", tone: "danger" });
    }
  };

  const [loaded, setLoaded] = useState<EchelonResponse | null>(null);
  const [sectorSort, setSectorSort] = useState<"resonance" | "turnover">("resonance");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadSeq, setReloadSeq] = useState(0);
  const tradeDate = rollingDays[dayIdx]?.iso ?? "";
  const data = loaded?.trade_date === tradeDate ? loaded : null;
  const day = dayIdx < rollingDays.length - 1 ? tradeDate : undefined;

  const safetyMode = echelonMode === "SAFETY";
  const tactical = useLadderTactical(tradeDate, Boolean(day));
  const ladder: LadderActions = {
    ...tactical,
    onSelectStock: (symbol) => selectStock(symbol, true, {
      title: echelonMode === "FUNNEL" ? "连板梯队晋级图谱" : "连板梯队",
      day,
      items: data?.ladder_tiers.flatMap((tier) =>
        tier.stocks.map((stock) => ({
          symbol: stock.symbol,
          name: stock.name,
          tag: `${tier.tier_label} · ${stock.theme_name}`,
        }))
      ) ?? [],
    }),
    onQuickBattlePlan: handleQuickPool,
    onContextMenuStock: (e, symbol, name) => {
      e.preventDefault();
      openStockContextMenu({ x: e.clientX, y: e.clientY, symbol, name });
    },
  };

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    if (sp.get("tab") === "safety") {
      setEchelonMode("SAFETY");
    }
  }, [setEchelonMode]);

  useEffect(() => {
    let active = true;
    setLoaded(null);
    if (!tradeDate) {
      setLoadError("暂无可核对的交易日，请在日历中选择有行情的日期。");
      return;
    }
    if (safetyMode) return;
    setLoadError(null);
    api
      .echelonBoardLadder(tradeDate, sectorSort)
      .then((res) => {
        if (!active) return;
        if (res.trade_date !== tradeDate) {
          setLoadError("未取得所选日期的梯队记录");
          return;
        }
        setLoaded(res);
        setLoadError(null);
      })
      .catch(() => {
        if (!active) return;
        setLoadError("连板梯队数据加载失败，请点击重试");
      });
    return () => {
      active = false;
    };
  }, [tradeDate, sectorSort, reloadSeq, safetyMode]);

  return (
    <div className="flex min-h-0 min-w-0 flex-col lg:h-full" data-preview-day={day}>
      <MarketSubnav>
        <UnderlineTabs
          size="inline"
          ariaLabel="连板梯队视角切换"
          items={ECHELON_TABS}
          activeKey={echelonMode}
          onChange={setEchelonMode}
          rightSlot={<TradingCalendarPicker align="right" />}
        />
      </MarketSubnav>

      <div className="desk-scroll mx-auto min-h-0 w-full max-w-[1680px] space-y-2 p-1.5 lg:flex-1 lg:overflow-y-auto">
        {echelonMode === "SAFETY" ? (
          <SafetySpaceMatrix key={tradeDate} tradeDate={tradeDate} />
        ) : !data ? (
          loadError ? (
            <div className="mx-auto max-w-md rounded-md border border-statusDanger/35 bg-statusDanger/10 p-5 text-center text-xs text-statusDanger">
              <div className="font-semibold">{loadError}</div>
              <button
                type="button"
                onClick={() => setReloadSeq((n) => n + 1)}
                className="mt-3 rounded-md border border-statusDanger/50 px-3 py-1 font-semibold hover:bg-statusDanger hover:text-white"
              >
                重新加载
              </button>
            </div>
          ) : (
            <div className="space-y-3">
              <PanelCardSkeleton cards={3} label="正在加载连板梯队与晋级图谱" />
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                <ChartSkeleton heightClass="h-[310px]" label="正在构建主力资金流向图" />
                <ChartSkeleton heightClass="h-[310px]" label="正在构建板块强弱热力图" />
              </div>
            </div>
          )
        ) : echelonMode === "FUNNEL" ? (
          <LadderFunnelMap data={data} {...ladder} />
        ) : echelonMode === "TODAY" ? (
          <section className="space-y-2">
            {!data.ladder_tiers.length && <p className="py-8 text-center text-xs text-ink2">当日暂无连板明细</p>}
            {data.ladder_tiers.map((tier) => (
              <div key={tier.tier_label} className="overflow-hidden rounded-md border border-hairline bg-panel">
                <header className="flex h-8 items-center justify-between border-b border-hairline bg-rail/60 px-3 text-xs">
                  <h2 className="font-mono-num flex items-center gap-1.5 font-semibold text-ink1">
                    <Layers size={14} className="text-optic" />{tier.tier_label}
                  </h2>
                  <span className="font-mono-num text-[11px] text-ink2">{tier.stocks.length} 只</span>
                </header>
                <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,264px),1fr))] gap-1.5 p-2">
                  {tier.stocks.map((stock) => (
                    <LadderStockTile key={stock.symbol} stock={stock} detail {...ladder} />
                  ))}
                </div>
              </div>
            ))}
          </section>
        ) : (
          <section className="overflow-hidden rounded-md border border-hairline bg-panel">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[680px] text-left text-xs">
                <thead className="border-b border-hairline bg-rail/70 text-[11px] text-ink2">
                  <tr>
                    <th className="py-2 pl-3 font-medium">标的 / 驱动属性</th>
                    <th className="py-2 font-medium">所属题材</th>
                    {(data?.evo_dates ?? []).map((d) => (
                      <th key={d.iso} className="font-mono-num py-2 text-center font-medium">
                        {d.mmdd}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline">
                  {(data?.evo_matrix ?? []).map((row) => (
                    <tr
                      key={row.symbol}
                      tabIndex={0}
                      data-preview-symbol={row.symbol}
                      data-stock-name={row.name}
                      onClick={() =>
                        selectStock(row.symbol, true, {
                          title: "近5日晋级演化",
                          day,
                          items: (data?.evo_matrix ?? []).map((r) => ({
                            symbol: r.symbol,
                            name: r.name,
                            tag: r.theme_name,
                          })),
                        })
                      }
                      onContextMenu={(e) => {
                        e.preventDefault();
                        openStockContextMenu({
                          x: e.clientX,
                          y: e.clientY,
                          symbol: row.symbol,
                          name: row.name,
                        });
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          e.currentTarget.click();
                        }
                      }}
                      className="cursor-pointer hover:bg-subtle"
                    >
                      <td className="px-3 py-1.5">
                        <span className="font-semibold text-ink1">{row.name}</span>
                        <span className="font-mono-num ml-1.5 text-[10px] text-ink2">
                          {row.symbol.split(".")[0]}
                        </span>
                        <span
                          className={`ml-2 rounded-[3px] border px-1.5 py-0.5 text-[10px] ${drvBadgeStyle(row.drv_class)}`}
                        >
                          {row.drv_label}
                        </span>
                      </td>
                      <td className="py-1.5 text-ink2">{row.theme_name}</td>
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
                          <td key={idx} className="py-1.5 text-center">
                            <span
                              className={`font-mono-num inline-block rounded-[3px] px-1.5 py-0.5 text-[11px] ${badge}`}
                            >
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
          <section className="grid grid-cols-1 gap-2 lg:grid-cols-12">
            <div className="min-w-0 rounded-md border border-hairline bg-panel px-2 pb-2 lg:col-span-6">
              <div className="-mx-2 mb-2 flex min-h-[34px] items-center gap-1.5 border-b border-hairline bg-rail/60 px-3 text-xs font-semibold text-ink1">
                <Network className="h-3.5 w-3.5 text-optic" />
                主力资金流向图 <span className="text-[10px] font-normal text-ink2">资金来源 → 核心主线 → 前排龙头</span>
              </div>
              {data.sankey.nodes.length > 0 && data.sankey.links.length > 0 ? (
                <CapitalSankeyChart
                  sankey={data.sankey}
                  opticTheme={opticTheme}
                  onSelectSymbol={(sym) => selectStock(sym, true, { day, title: "连板梯队", items: [] })}
                />
              ) : (
                <p className="py-10 text-center text-xs text-ink2">当日暂无可核对的资金流向数据</p>
              )}
            </div>

            <div className="min-w-0 rounded-md border border-hairline bg-panel px-2 pb-2 lg:col-span-6">
              <div className="-mx-2 mb-2 flex min-h-[34px] flex-wrap items-center justify-between gap-1 border-b border-hairline bg-rail/60 px-3 py-1 text-xs font-semibold text-ink1">
                <div className="flex items-center gap-1.5">
                  <TrendingUp className="h-3.5 w-3.5 text-up" />
                  {sectorSort === "resonance" ? "板块共振强弱热力图" : "板块成交额 × 涨跌强弱热力图"}
                </div>
                <div className="flex items-center divide-x divide-hairline overflow-hidden rounded-[4px] border border-hairline bg-panel text-[11px]">
                  <button
                    type="button"
                    aria-pressed={sectorSort === "resonance"}
                    onClick={() => setSectorSort("resonance")}
                    className={`px-2 py-0.5 font-medium ${
                      sectorSort === "resonance" ? "bg-optic/10 font-semibold text-optic" : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    按共振强度
                  </button>
                  <button
                    type="button"
                    aria-pressed={sectorSort === "turnover"}
                    onClick={() => setSectorSort("turnover")}
                    className={`px-2 py-0.5 font-medium ${
                      sectorSort === "turnover"
                        ? "bg-optic/10 font-semibold text-optic"
                        : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    按成交规模
                  </button>
                </div>
              </div>
              {data.treemap.children.some((sector) => sector.children.length > 0) ? (
                <SectorTreemapChart
                  treemap={data.treemap}
                  opticTheme={opticTheme}
                  onSelectSymbol={(sym) => selectStock(sym, true, { day, title: "连板梯队", items: [] })}
                />
              ) : (
                <p className="py-10 text-center text-xs text-ink2">当日暂无可核对的板块强弱数据</p>
              )}
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
