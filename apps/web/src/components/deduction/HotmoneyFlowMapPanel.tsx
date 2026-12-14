"use client";

import { reviewMetric } from "@/lib/reviewMetric";
import { useMemo, useRef, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import {
  Download,
  Filter,
  Maximize2,
  Network,
  Plus,
  ShieldCheck,
  TrendingDown,
  TrendingUp,
  X,
} from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { EmotionHeaderData, FlowLinkItem, FlowMapData } from "@/types/terminal";
import { HotmoneyFlowGraphSvg } from "./HotmoneyFlowGraphSvg";
import { exportFlowMapSvgToPng, fmtAbsWan, fmtWanShort } from "./hotmoneyFlowUtils";

type FlowFilterMode = "all" | "high_only" | "buy_only" | "sell_only";

interface HotmoneyFlowMapPanelProps {
  data: FlowMapData;
  emotionHeader: EmotionHeaderData;
  onSelectStock: (symbol: string) => void;
  onAddToPlan: (symbol: string, name: string) => void;
}

/** Left Sub-Tab: 「一图看游资」3-Column Visual Capital Flow Map. */
export function HotmoneyFlowMapPanel({
  data,
  emotionHeader,
  onSelectStock,
  onAddToPlan,
}: HotmoneyFlowMapPanelProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [filterMode, setFilterMode] = useState<FlowFilterMode>("all");
  const [hoverId, setHoverId] = useState<string | null>(null);
  const [hoverLink, setHoverLink] = useState<FlowLinkItem | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [exporting, setExporting] = useState(false);

  const svgRef = useRef<SVGSVGElement | null>(null);
  const fullSvgRef = useRef<SVGSVGElement | null>(null);

  const filteredGraph = useMemo(() => {
    const flinks = data.links.filter((l) => {
      if (filterMode === "high_only") return l.auth_grade === "HIGH";
      if (filterMode === "buy_only") return l.direction === "BUY";
      if (filterMode === "sell_only") return l.direction === "SELL";
      return true;
    });
    const capIds = new Set(flinks.map((l) => l.capital_id));
    const thmIds = new Set(flinks.map((l) => l.theme_id));
    const stkIds = new Set(flinks.map((l) => l.stock_id));
    return {
      links: flinks,
      capNodes: data.capital_nodes.filter((c) => capIds.has(c.id)),
      themeNodes: data.theme_nodes.filter((t) => thmIds.has(t.id)),
      stockNodes: data.stock_nodes.filter((s) => stkIds.has(s.id)),
    };
  }, [data, filterMode]);

  const hoveredStock = useMemo(() => {
    if (hoverLink) return data.stock_nodes.find((s) => s.id === hoverLink.stock_id) ?? null;
    if (hoverId?.startsWith("stk_")) return data.stock_nodes.find((s) => s.id === hoverId) ?? null;
    return null;
  }, [data.stock_nodes, hoverId, hoverLink]);

  const inspectorText = useMemo(() => {
    if (hoverLink) {
      const cap = data.capital_nodes.find((c) => c.id === hoverLink.capital_id);
      const dir = hoverLink.direction === "BUY" ? "买入" : "卖出";
      return `${cap?.label || "席位"} ${dir} ${hoverLink.stock_name} ${fmtAbsWan(hoverLink.amount_wan)}【${hoverLink.auth_label}】— ${hoverLink.auth_reason}`;
    }
    if (hoverId) {
      const cap = data.capital_nodes.find((c) => c.id === hoverId);
      if (cap) {
        const rel = filteredGraph.links.filter((l) => l.capital_id === cap.id);
        const topList = rel
          .slice(0, 3)
          .map((l) => `${l.stock_name}(${l.direction === "BUY" ? "买" : "卖"}${fmtAbsWan(l.amount_wan)})`)
          .join("、");
        return `【${cap.label} · ${cap.auth_label}】当日净额 ${fmtWanShort(cap.net_wan)}，涉及：${topList}`;
      }
      const thm = data.theme_nodes.find((t) => t.id === hoverId);
      if (thm) {
        return `【${thm.label} · ${thm.tier_tag}（${thm.trend_pos}）】今日 ${fmtPct(thm.pct_chg)}，5日 ${fmtPct(thm.cum_5d_pct)} / 10日 ${fmtPct(thm.cum_10d_pct)}，龙虎榜净额 ${fmtWanShort(thm.net_wan)}`;
      }
      const stk = data.stock_nodes.find((s) => s.id === hoverId);
      if (stk) {
        return `【${stk.name} ${stk.code} · ${stk.structure_tag}】涨跌 ${fmtPct(stk.pct_chg)}，榜净 ${stk.lhb_net_yi >= 0 ? "+" : ""}${stk.lhb_net_yi.toFixed(2)}亿（点击节点看 K 线）`;
      }
    }
    return "悬停任意游资、题材或标的即可高亮完整三栏资金路径；点击右侧标的直看 K 线，点击右上角可导出高清复盘图。";
  }, [data, filteredGraph.links, hoverId, hoverLink]);

  const handleExportPng = async () => {
    const svgEl = fullscreen ? fullSvgRef.current : svgRef.current;
    if (!svgEl || exporting) return;
    setExporting(true);
    try {
      await exportFlowMapSvgToPng({
        svgEl,
        opticTheme,
        colorScheme: useTerminalStore.getState().colorScheme,
        tradeDate: data.trade_date,
        emotionHeader,
      });
      pushToast({ title: `已导出高清复盘图：PGC游资动向_${data.trade_date}.png`, tone: "success" });
    } catch {
      pushToast({ title: "导出图片失败，请重试", tone: "danger" });
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-app text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail px-3.5 py-2">
        <div className="flex flex-wrap items-center gap-1">
          {[
            { id: "all" as const, label: `全部流向 (${data.links.length})`, icon: Network },
            { id: "high_only" as const, label: `仅高可信真席 (${data.summary.high_conf_links})`, icon: ShieldCheck },
            { id: "buy_only" as const, label: `仅主买 (${data.summary.buy_total_yi.toFixed(1)}亿)`, icon: TrendingUp },
            { id: "sell_only" as const, label: `仅砸盘 (${data.summary.sell_total_yi.toFixed(1)}亿)`, icon: TrendingDown },
          ].map((btn) => {
            const Icon = btn.icon;
            const active = filterMode === btn.id;
            return (
              <button
                key={btn.id}
                type="button"
                onClick={() => setFilterMode(btn.id)}
                className={`flex items-center gap-1 rounded-md border px-2 py-1 text-[10.5px] font-semibold transition-colors ${
                  active
                    ? btn.id === "sell_only"
                      ? "border-down/60 bg-down/15 text-down"
                      : btn.id === "buy_only"
                      ? "border-up/60 bg-up/15 text-up"
                      : "border-optic/60 bg-optic/15 text-optic"
                    : "border-hairline bg-panel text-ink2 hover:text-ink1"
                }`}
              >
                <Icon className="h-3 w-3" />
                {btn.label}
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setFullscreen(true)}
            className="flex items-center gap-1 rounded-md border border-hairline bg-panel px-2 py-1 text-[10.5px] font-medium text-ink1 hover:border-optic/60 hover:text-optic"
          >
            <Maximize2 className="h-3 w-3" />
            全屏大图
          </button>
          <button
            type="button"
            disabled={exporting || filteredGraph.links.length === 0}
            onClick={handleExportPng}
            className="flex items-center gap-1 rounded-md bg-gold px-2.5 py-1 text-[10.5px] font-bold text-slate-950 hover:opacity-90 disabled:opacity-40"
          >
            <Download className="h-3 w-3" />
            {exporting ? "导出中..." : "导出高清图"}
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel/70 px-3.5 py-1 text-[10px] text-ink2">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-0.5 w-4 bg-up" />
            真席主买
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-0.5 w-4 bg-down" />
            主力砸盘
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-0.5 w-4 border-t-2 border-dashed border-gold" />
            疑似蹭席/套壳
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-0.5 w-4 border-t-2 border-dashed border-purpleWarn" />
            混居量化
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-0.5 w-4 border-t-2 border-dotted border-down" />
            拉萨接盘
          </span>
        </div>
        <span className="font-mono-num hidden sm:inline">
          <Filter className="mr-1 inline h-3 w-3 text-optic" />
          蹭席/套壳 {data.summary.suspect_links}条 · 量化混居 {data.summary.quant_links}条
        </span>
      </div>

      <div className="min-h-0 flex-1 overflow-auto p-2.5">
        {filteredGraph.links.length === 0 ? (
          <div className="flex h-full min-h-[260px] flex-col items-center justify-center gap-1.5 rounded-lg border border-dashed border-hairline text-xs text-ink2">
            <span>当前筛选条件下暂无龙虎榜资金流向连线</span>
            {filterMode !== "all" && (
              <button
                type="button"
                onClick={() => setFilterMode("all")}
                className="rounded bg-optic/15 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic/25"
              >
                切回全部流向
              </button>
            )}
          </div>
        ) : (
          <div className="min-w-[780px] overflow-hidden rounded-lg border border-hairline">
            <HotmoneyFlowGraphSvg
              capNodes={filteredGraph.capNodes}
              themeNodes={filteredGraph.themeNodes}
              stockNodes={filteredGraph.stockNodes}
              links={filteredGraph.links}
              opticTheme={opticTheme}
              svgRef={svgRef}
              hoverId={hoverId}
              setHoverId={setHoverId}
              hoverLink={hoverLink}
              setHoverLink={setHoverLink}
              onSelectStock={onSelectStock}
              onSelectCapital={openSeatDossier}
            />
          </div>
        )}
      </div>

      <div className="flex shrink-0 items-center justify-between gap-2 border-t border-hairline bg-panel px-3.5 py-1.5 text-[11px]">
        <span className="truncate text-ink1">{inspectorText}</span>
        {hoveredStock && (
          <button
            type="button"
            onClick={() => onAddToPlan(hoveredStock.symbol, hoveredStock.name)}
            className="flex shrink-0 items-center gap-0.5 rounded bg-optic/15 px-2 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
          >
            <Plus className="h-3 w-3" />
            {hoveredStock.name} 加入计划
          </button>
        )}
      </div>

      <Dialog.Root open={fullscreen} onOpenChange={setFullscreen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/75 backdrop-blur-sm" />
          <Dialog.Content className="fixed inset-4 z-50 flex flex-col overflow-hidden rounded-xl border border-hairline bg-app shadow-2xl outline-none">
            <div className="flex items-center justify-between border-b border-hairline bg-panel px-4 py-2.5">
              <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
                <Network className="h-4 w-4 text-optic" />
                游资动向一张图 · {data.trade_date}（{emotionHeader.stage_label} {reviewMetric(emotionHeader.temperature, 0, "°")}）
              </Dialog.Title>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={exporting || filteredGraph.links.length === 0}
                  onClick={handleExportPng}
                  className="flex items-center gap-1 rounded-md bg-gold px-3 py-1 text-xs font-bold text-slate-950 hover:opacity-90"
                >
                  <Download className="h-3.5 w-3.5" />
                  导出高清图
                </button>
                <Dialog.Close className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1">
                  <X className="h-4 w-4" />
                </Dialog.Close>
              </div>
            </div>
            <div className="min-h-0 flex-1 overflow-auto p-4">
              <div className="mx-auto max-w-[1360px] overflow-hidden rounded-lg border border-hairline">
                <HotmoneyFlowGraphSvg
                  capNodes={filteredGraph.capNodes}
                  themeNodes={filteredGraph.themeNodes}
                  stockNodes={filteredGraph.stockNodes}
                  links={filteredGraph.links}
                  opticTheme={opticTheme}
                  svgRef={fullSvgRef}
                  hoverId={hoverId}
                  setHoverId={setHoverId}
                  hoverLink={hoverLink}
                  setHoverLink={setHoverLink}
                  onSelectStock={(sym) => {
                    setFullscreen(false);
                    onSelectStock(sym);
                  }}
                  onSelectCapital={(traderName) => {
                    setFullscreen(false);
                    openSeatDossier(traderName);
                  }}
                />
              </div>
            </div>
            <div className="border-t border-hairline bg-panel px-4 py-2 text-xs text-ink1">
              {inspectorText}
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
