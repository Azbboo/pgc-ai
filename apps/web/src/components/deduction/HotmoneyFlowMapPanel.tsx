"use client";

import { useMemo, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { linkHorizontal } from "d3";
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
import type {
  EmotionHeaderData,
  FlowCapitalNode,
  FlowLinkItem,
  FlowMapData,
  FlowStockNode,
  FlowThemeNode,
  OpticTheme,
} from "@/types/terminal";

type FlowFilterMode = "all" | "high_only" | "buy_only" | "sell_only";

function fmtWanShort(wan: number): string {
  const abs = Math.abs(wan);
  const sign = wan >= 0 ? "+" : "-";
  if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(2)}亿`;
  return `${sign}${abs.toFixed(0)}万`;
}

function fmtAbsWan(wan: number): string {
  const abs = Math.abs(wan);
  if (abs >= 10000) return `${(abs / 10000).toFixed(2)}亿`;
  return `${abs.toFixed(0)}万`;
}

function paletteForTheme(opticTheme: OpticTheme) {
  const isLight = opticTheme === "daylight";
  return {
    bg: isLight ? "#f4f6fa" : "#070a0f",
    cardBg: isLight ? "#ffffff" : "#0e131c",
    cardBgHover: isLight ? "#f1f5f9" : "#161e2c",
    cardStroke: isLight ? "rgba(15,23,42,0.14)" : "rgba(148,163,184,0.20)",
    ink1: isLight ? "#0f172a" : "#f1f5f9",
    ink2: isLight ? "#475569" : "#94a3b8",
    up: isLight ? "#e11d48" : "#f23645",
    down: isLight ? "#059669" : "#089981",
    gold: isLight ? "#d97706" : "#f59e0b",
    optic: isLight ? "#0284c7" : "#38bdf8",
    purple: isLight ? "#9333ea" : "#c084fc",
    headerBg: isLight ? "#e2e8f0" : "#111827",
  };
}

function linkStyle(link: FlowLinkItem, pal: ReturnType<typeof paletteForTheme>) {
  if (link.auth_grade === "LASA") {
    return { stroke: pal.down, dash: "3 3", label: "拉萨散户" };
  }
  if (link.auth_grade === "MIXED_QUANT") {
    return { stroke: pal.purple, dash: "5 4", label: "量化/混居" };
  }
  if (link.auth_grade === "SPOOF_RISK" || link.auth_grade === "SUSPECT") {
    return { stroke: pal.gold, dash: "6 4", label: link.auth_label };
  }
  if (link.direction === "BUY") {
    return { stroke: pal.up, dash: undefined, label: "真主力主买" };
  }
  return { stroke: pal.down, dash: undefined, label: "主力兑现砸盘" };
}

function tierColor(tier: string, pal: ReturnType<typeof paletteForTheme>): string {
  if (tier === "持续主线") return pal.up;
  if (tier === "主线发酵") return pal.gold;
  if (tier === "新启动试错") return pal.optic;
  if (tier === "超跌反抽") return pal.down;
  return pal.ink2;
}

function capAccentColor(node: FlowCapitalNode, pal: ReturnType<typeof paletteForTheme>): string {
  if (node.group === "HOT_HIGH") return node.action === "SELL" ? pal.down : pal.up;
  if (node.group === "INST_NORTH") return pal.optic;
  if (node.group === "LASA") return pal.down;
  return node.auth_grade === "MIXED_QUANT" ? pal.purple : pal.gold;
}

function authShortTag(grade: FlowCapitalNode["auth_grade"]): string {
  if (grade === "HIGH") return "高可信";
  if (grade === "SPOOF_RISK") return "警惕套壳";
  if (grade === "SUSPECT") return "疑似蹭席";
  if (grade === "MIXED_QUANT") return "混居量化";
  if (grade === "LASA") return "拉萨散户";
  return "席位";
}

interface FlowGraphCanvasProps {
  capNodes: FlowCapitalNode[];
  themeNodes: FlowThemeNode[];
  stockNodes: FlowStockNode[];
  links: FlowLinkItem[];
  opticTheme: OpticTheme;
  svgRef: React.RefObject<SVGSVGElement | null>;
  hoverId: string | null;
  setHoverId: (id: string | null) => void;
  hoverLink: FlowLinkItem | null;
  setHoverLink: (lnk: FlowLinkItem | null) => void;
  onSelectStock: (symbol: string) => void;
  onSelectCapital: (traderName: string) => void;
}

function FlowGraphSvg({
  capNodes,
  themeNodes,
  stockNodes,
  links,
  opticTheme,
  svgRef,
  hoverId,
  setHoverId,
  hoverLink,
  setHoverLink,
  onSelectStock,
  onSelectCapital,
}: FlowGraphCanvasProps) {
  const pal = paletteForTheme(opticTheme);

  const layout = useMemo(() => {
    const W = 980;
    const topPad = 36;
    const bottomPad = 24;
    const colW = 216;
    const col1X = 16;
    const col2X = Math.round((W - colW) / 2);
    const col3X = W - colW - 16;

    const capH = 44;
    const capGap = 8;
    const thmH = 58;
    const thmGap = 12;
    const stkH = 48;
    const stkGap = 8;

    const h1 = capNodes.length * (capH + capGap);
    const h2 = themeNodes.length * (thmH + thmGap);
    const h3 = stockNodes.length * (stkH + stkGap);
    const innerH = Math.max(360, h1, h2, h3);
    const H = topPad + innerH + bottomPad;

    const distributeY = <T extends { id: string }>(items: T[], itemH: number, minGap: number) => {
      const totalH = items.length * itemH + Math.max(0, items.length - 1) * minGap;
      const startY = topPad + Math.max(0, (innerH - totalH) / 2);
      const map = new Map<string, { x: number; y: number; w: number; h: number; cy: number; item: T }>();
      items.forEach((item, idx) => {
        const y = startY + idx * (itemH + minGap);
        map.set(item.id, { x: 0, y, w: colW, h: itemH, cy: y + itemH / 2, item });
      });
      return map;
    };

    const capMap = distributeY(capNodes, capH, capGap);
    capMap.forEach((v) => {
      v.x = col1X;
    });
    const thmMap = distributeY(themeNodes, thmH, thmGap);
    thmMap.forEach((v) => {
      v.x = col2X;
    });
    const stkMap = distributeY(stockNodes, stkH, stkGap);
    stkMap.forEach((v) => {
      v.x = col3X;
    });

    const curve = linkHorizontal<{ source: [number, number]; target: [number, number] }, [number, number]>()
      .x((d) => d[0])
      .y((d) => d[1]);

    // Aggregate Cap -> Theme ribbons & Theme -> Stock ribbons so lines stay clean and readable
    const capThmAgg = new Map<
      string,
      {
        key: string;
        capital_id: string;
        theme_id: string;
        amount_wan: number;
        sample: FlowLinkItem;
        stock_ids: Set<string>;
      }
    >();
    const thmStkAgg = new Map<
      string,
      {
        key: string;
        theme_id: string;
        stock_id: string;
        amount_wan: number;
        sample: FlowLinkItem;
        capital_ids: Set<string>;
      }
    >();

    for (const lnk of links) {
      const k1 = `${lnk.capital_id}::${lnk.theme_id}::${lnk.direction}::${lnk.auth_grade}`;
      const e1 = capThmAgg.get(k1);
      if (e1) {
        e1.amount_wan += lnk.amount_wan;
        e1.stock_ids.add(lnk.stock_id);
      } else {
        capThmAgg.set(k1, {
          key: k1,
          capital_id: lnk.capital_id,
          theme_id: lnk.theme_id,
          amount_wan: lnk.amount_wan,
          sample: lnk,
          stock_ids: new Set([lnk.stock_id]),
        });
      }

      const k2 = `${lnk.theme_id}::${lnk.stock_id}::${lnk.direction}::${lnk.auth_grade}`;
      const e2 = thmStkAgg.get(k2);
      if (e2) {
        e2.amount_wan += lnk.amount_wan;
        e2.capital_ids.add(lnk.capital_id);
      } else {
        thmStkAgg.set(k2, {
          key: k2,
          theme_id: lnk.theme_id,
          stock_id: lnk.stock_id,
          amount_wan: lnk.amount_wan,
          sample: lnk,
          capital_ids: new Set([lnk.capital_id]),
        });
      }
    }

    const leftRibbons = Array.from(capThmAgg.values())
      .map((r) => {
        const src = capMap.get(r.capital_id);
        const dst = thmMap.get(r.theme_id);
        if (!src || !dst) return null;
        const d = curve({
          source: [src.x + src.w, src.cy],
          target: [dst.x, dst.cy],
        });
        const width = Math.max(1.6, Math.min(7.5, Math.sqrt(Math.max(r.amount_wan, 100)) * 0.065));
        return { ...r, path: d || "", width };
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);

    const rightRibbons = Array.from(thmStkAgg.values())
      .map((r) => {
        const src = thmMap.get(r.theme_id);
        const dst = stkMap.get(r.stock_id);
        if (!src || !dst) return null;
        const d = curve({
          source: [src.x + src.w, src.cy],
          target: [dst.x, dst.cy],
        });
        const width = Math.max(1.6, Math.min(7.5, Math.sqrt(Math.max(r.amount_wan, 100)) * 0.065));
        return { ...r, path: d || "", width };
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);

    return { W, H, col1X, col2X, col3X, colW, capMap, thmMap, stkMap, leftRibbons, rightRibbons };
  }, [capNodes, themeNodes, stockNodes, links]);

  // Compute connected node/link sets for instant path highlighting on hover
  const activeSet = useMemo(() => {
    if (!hoverId && !hoverLink) return null;
    const ids = new Set<string>();
    const activeLinks = links.filter((l) => {
      if (hoverLink) return l.id === hoverLink.id || (l.capital_id === hoverLink.capital_id && l.stock_id === hoverLink.stock_id);
      return l.capital_id === hoverId || l.theme_id === hoverId || l.stock_id === hoverId;
    });
    for (const l of activeLinks) {
      ids.add(l.capital_id);
      ids.add(l.theme_id);
      ids.add(l.stock_id);
    }
    if (hoverId) ids.add(hoverId);
    return { ids, activeLinks };
  }, [hoverId, hoverLink, links]);

  return (
    <svg
      ref={svgRef}
      viewBox={`0 0 ${layout.W} ${layout.H}`}
      className="h-auto w-full select-none"
      style={{ backgroundColor: pal.bg, fontFamily: "'Plus Jakarta Sans', 'PingFang SC', 'Microsoft YaHei', sans-serif" }}
    >
      {/* Column Headers */}
      <g>
        <text x={layout.col1X + 4} y={20} fill={pal.ink2} fontSize="11" fontWeight="700">
          ① 资金阵营（点席位查历史战绩）
        </text>
        <text x={layout.col2X + 4} y={20} fill={pal.ink2} fontSize="11" fontWeight="700">
          ② 题材定性（真主线 vs 超跌反抽）
        </text>
        <text x={layout.col3X + 4} y={20} fill={pal.ink2} fontSize="11" fontWeight="700">
          ③ 上榜核心标的（点击看 K 线）
        </text>
      </g>

      {/* Left Ribbons: Capital -> Theme */}
      <g fill="none">
        {layout.leftRibbons.map((rb) => {
          const st = linkStyle(rb.sample, pal);
          const isHi =
            !activeSet ||
            (activeSet.ids.has(rb.capital_id) &&
              activeSet.ids.has(rb.theme_id) &&
              Array.from(rb.stock_ids).some((sid) => activeSet.ids.has(sid)));
          return (
            <path
              key={rb.key}
              d={rb.path}
              stroke={st.stroke}
              strokeWidth={isHi && activeSet ? Math.max(rb.width, 3) : rb.width}
              strokeDasharray={st.dash}
              strokeOpacity={isHi ? (activeSet ? 0.92 : 0.48) : 0.08}
              className="cursor-pointer transition-opacity"
              onMouseEnter={() => {
                setHoverId(null);
                setHoverLink(rb.sample);
              }}
              onMouseLeave={() => setHoverLink(null)}
            />
          );
        })}
      </g>

      {/* Right Ribbons: Theme -> Stock */}
      <g fill="none">
        {layout.rightRibbons.map((rb) => {
          const st = linkStyle(rb.sample, pal);
          const isHi =
            !activeSet ||
            (activeSet.ids.has(rb.theme_id) &&
              activeSet.ids.has(rb.stock_id) &&
              Array.from(rb.capital_ids).some((cid) => activeSet.ids.has(cid)));
          return (
            <path
              key={rb.key}
              d={rb.path}
              stroke={st.stroke}
              strokeWidth={isHi && activeSet ? Math.max(rb.width, 3) : rb.width}
              strokeDasharray={st.dash}
              strokeOpacity={isHi ? (activeSet ? 0.92 : 0.48) : 0.08}
              className="cursor-pointer transition-opacity"
              onMouseEnter={() => {
                setHoverId(null);
                setHoverLink(rb.sample);
              }}
              onMouseLeave={() => setHoverLink(null)}
            />
          );
        })}
      </g>

      {/* Column 1 Nodes: Capital Camps */}
      <g>
        {Array.from(layout.capMap.values()).map(({ x, y, w, h, item }) => {
          const accent = capAccentColor(item, pal);
          const isHi = !activeSet || activeSet.ids.has(item.id);
          const isDashed = item.group === "QUANT_SUSPECT" || item.group === "LASA";
          return (
            <g
              key={item.id}
              opacity={isHi ? 1 : 0.22}
              className="cursor-pointer transition-opacity"
              onClick={() => onSelectCapital(item.label)}
              onMouseEnter={() => {
                setHoverLink(null);
                setHoverId(item.id);
              }}
              onMouseLeave={() => setHoverId(null)}
            >
              <rect
                x={x}
                y={y}
                width={w}
                height={h}
                rx={7}
                fill={hoverId === item.id ? pal.cardBgHover : pal.cardBg}
                stroke={hoverId === item.id ? accent : pal.cardStroke}
                strokeWidth={hoverId === item.id ? 1.5 : 1}
                strokeDasharray={isDashed ? "4 3" : undefined}
              />
              <rect x={x} y={y + 6} width={3.5} height={h - 12} rx={1.5} fill={accent} />
              <text x={x + 11} y={y + 18} fill={pal.ink1} fontSize="11.5" fontWeight="700">
                {item.label.length > 10 ? `${item.label.slice(0, 10)}…` : item.label}
              </text>
              <text
                x={x + w - 8}
                y={y + 18}
                textAnchor="end"
                fill={item.net_wan >= 0 ? pal.up : pal.down}
                fontSize="11"
                fontWeight="700"
                fontFamily="'JetBrains Mono', monospace"
              >
                {fmtWanShort(item.net_wan)}
              </text>
              <text x={x + 11} y={y + 34} fill={accent} fontSize="9.5" fontWeight="600">
                {authShortTag(item.auth_grade)} · {item.group_label}
              </text>
              <text
                x={x + w - 8}
                y={y + 34}
                textAnchor="end"
                fill={pal.ink2}
                fontSize="9.5"
                fontFamily="'JetBrains Mono', monospace"
              >
                {item.stock_count}股
              </text>
            </g>
          );
        })}
      </g>

      {/* Column 2 Nodes: Themes with 5-Tier Truth Tag */}
      <g>
        {Array.from(layout.thmMap.values()).map(({ x, y, w, h, item }) => {
          const tCol = tierColor(item.tier_tag, pal);
          const isHi = !activeSet || activeSet.ids.has(item.id);
          return (
            <g
              key={item.id}
              opacity={isHi ? 1 : 0.22}
              className="cursor-pointer transition-opacity"
              onMouseEnter={() => {
                setHoverLink(null);
                setHoverId(item.id);
              }}
              onMouseLeave={() => setHoverId(null)}
            >
              <rect
                x={x}
                y={y}
                width={w}
                height={h}
                rx={8}
                fill={hoverId === item.id ? pal.cardBgHover : pal.cardBg}
                stroke={hoverId === item.id ? tCol : pal.cardStroke}
                strokeWidth={hoverId === item.id ? 1.6 : 1}
              />
              <rect x={x} y={y + 6} width={4} height={h - 12} rx={2} fill={tCol} />
              <text x={x + 12} y={y + 20} fill={pal.ink1} fontSize="12" fontWeight="700">
                {item.label.length > 9 ? `${item.label.slice(0, 9)}…` : item.label}
              </text>
              <text
                x={x + w - 8}
                y={y + 20}
                textAnchor="end"
                fill={tCol}
                fontSize="10"
                fontWeight="700"
              >
                {item.tier_tag}
              </text>
              <text x={x + 12} y={y + 36} fill={pal.ink2} fontSize="9.5">
                {item.trend_pos}
              </text>
              <text
                x={x + w - 8}
                y={y + 36}
                textAnchor="end"
                fill={item.pct_chg >= 0 ? pal.up : pal.down}
                fontSize="10"
                fontWeight="700"
                fontFamily="'JetBrains Mono', monospace"
              >
                今 {fmtPct(item.pct_chg)}
              </text>
              <text
                x={x + 12}
                y={y + 50}
                fill={pal.ink2}
                fontSize="9.2"
                fontFamily="'JetBrains Mono', monospace"
              >
                5日 {item.cum_5d_pct >= 0 ? "+" : ""}
                {item.cum_5d_pct.toFixed(1)}% · 10日 {item.cum_10d_pct >= 0 ? "+" : ""}
                {item.cum_10d_pct.toFixed(1)}%
              </text>
            </g>
          );
        })}
      </g>

      {/* Column 3 Nodes: Listed Stocks (Clickable -> K-Line) */}
      <g>
        {Array.from(layout.stkMap.values()).map(({ x, y, w, h, item }) => {
          const sCol =
            item.structure_tone === "up"
              ? pal.up
              : item.structure_tone === "down"
              ? pal.down
              : item.structure_tone === "gold"
              ? pal.gold
              : pal.optic;
          const isHi = !activeSet || activeSet.ids.has(item.id);
          return (
            <g
              key={item.id}
              opacity={isHi ? 1 : 0.22}
              className="cursor-pointer transition-opacity"
              onMouseEnter={() => {
                setHoverLink(null);
                setHoverId(item.id);
              }}
              onMouseLeave={() => setHoverId(null)}
              onClick={() => onSelectStock(item.symbol)}
            >
              <rect
                x={x}
                y={y}
                width={w}
                height={h}
                rx={7}
                fill={hoverId === item.id ? pal.cardBgHover : pal.cardBg}
                stroke={hoverId === item.id ? sCol : pal.cardStroke}
                strokeWidth={hoverId === item.id ? 1.6 : 1}
              />
              <rect x={x + w - 3.5} y={y + 6} width={3.5} height={h - 12} rx={1.5} fill={sCol} />
              <text x={x + 10} y={y + 19} fill={pal.ink1} fontSize="11.5" fontWeight="700">
                {item.name}
              </text>
              <text
                x={x + w - 10}
                y={y + 19}
                textAnchor="end"
                fill={item.pct_chg >= 0 ? pal.up : pal.down}
                fontSize="11"
                fontWeight="700"
                fontFamily="'JetBrains Mono', monospace"
              >
                {fmtPct(item.pct_chg)}
              </text>
              <text x={x + 10} y={y + 36} fill={sCol} fontSize="9.5" fontWeight="600">
                {item.structure_tag.length > 9 ? `${item.structure_tag.slice(0, 9)}…` : item.structure_tag}
              </text>
              <text
                x={x + w - 10}
                y={y + 36}
                textAnchor="end"
                fill={item.lhb_net_yi >= 0 ? pal.up : pal.down}
                fontSize="9.5"
                fontFamily="'JetBrains Mono', monospace"
              >
                净{item.lhb_net_yi >= 0 ? "+" : ""}
                {item.lhb_net_yi.toFixed(2)}亿
              </text>
            </g>
          );
        })}
      </g>
    </svg>
  );
}

interface HotmoneyFlowMapPanelProps {
  data: FlowMapData;
  emotionHeader: EmotionHeaderData;
  onSelectStock: (symbol: string) => void;
  onAddToPlan: (symbol: string, name: string) => void;
}

/**
 * Left Sub-Tab: 「一图看游资」3-Column Visual Capital Flow Map
 * - Left: Stratified Capital Camps (高可信游资 / 机构北向 / 量化蹭席 / 拉萨天团)
 * - Middle: Theme Nodes with 5-Tier Multi-Day Truth Tags (持续主线 / 超跌反抽 ...)
 * - Right: Core Listed Stocks (Click -> K-Line)
 * - Features: Noise-Reduction Filter Pills + Hover Full-Path Highlight + Fullscreen Modal + 2x Retina PNG Export
 */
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
      const vb = svgEl.viewBox.baseVal;
      const svgW = vb.width || 980;
      const svgH = vb.height || 520;
      const headerH = 68;
      const footerH = 38;
      const scale = 2;

      const serializer = new XMLSerializer();
      const svgClone = svgEl.cloneNode(true) as SVGSVGElement;
      svgClone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      svgClone.setAttribute("width", String(svgW));
      svgClone.setAttribute("height", String(svgH));
      const svgStr = serializer.serializeToString(svgClone);
      const blob = new Blob([svgStr], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);

      await new Promise<void>((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
          try {
            const canvas = document.createElement("canvas");
            canvas.width = svgW * scale;
            canvas.height = (svgH + headerH + footerH) * scale;
            const ctx = canvas.getContext("2d");
            if (!ctx) throw new Error("Canvas context unavailable");
            ctx.scale(scale, scale);

            const pal = paletteForTheme(opticTheme);
            ctx.fillStyle = pal.bg;
            ctx.fillRect(0, 0, svgW, svgH + headerH + footerH);

            // Branded Header Banner
            ctx.fillStyle = pal.headerBg;
            ctx.fillRect(0, 0, svgW, headerH);
            ctx.fillStyle = pal.ink1;
            ctx.font = "bold 16px 'PingFang SC', 'Microsoft YaHei', sans-serif";
            ctx.fillText(`PGC 游资动向一张图 · ${data.trade_date}`, 18, 28);
            ctx.fillStyle = pal.gold;
            ctx.font = "bold 12px 'PingFang SC', 'Microsoft YaHei', sans-serif";
            ctx.fillText(
              `情绪周期：${emotionHeader.stage_label} ${emotionHeader.temperature}°（${emotionHeader.pulse_metrics.feel_tag}） · 明日建议仓位 ≤ ${emotionHeader.position_cap_pct}%`,
              18,
              50
            );

            // Draw SVG Flow Graph
            ctx.drawImage(img, 0, headerH, svgW, svgH);

            // Legend Footer
            ctx.fillStyle = pal.headerBg;
            ctx.fillRect(0, headerH + svgH, svgW, footerH);
            ctx.fillStyle = pal.ink2;
            ctx.font = "11px 'PingFang SC', 'Microsoft YaHei', sans-serif";
            ctx.fillText(
              "图例：红实线 = 高可信真席主买进攻 ｜ 绿实线 = 主力兑现砸盘 ｜ 琥珀虚线 = 疑似蹭席/警惕套壳 ｜ 紫虚线 = 量化/混居席位 ｜ 绿点线 = 拉萨散户接盘",
              18,
              headerH + svgH + 23
            );

            const a = document.createElement("a");
            a.download = `PGC游资动向_${data.trade_date}.png`;
            a.href = canvas.toDataURL("image/png");
            a.click();
            resolve();
          } catch (err) {
            reject(err);
          } finally {
            URL.revokeObjectURL(url);
          }
        };
        img.onerror = () => {
          URL.revokeObjectURL(url);
          reject(new Error("SVG 渲染失败"));
        };
        img.src = url;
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
      {/* Top Controls: Noise Filter + Legend + Fullscreen + Export PNG */}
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

      {/* Compact Color & Line Legend Strip */}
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

      {/* Main Scrollable 3-Column Visual Canvas */}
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
            <FlowGraphSvg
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

      {/* Pinned Bottom Path Inspector Bar */}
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

      {/* Fullscreen Interactive Modal (Radix Dialog) */}
      <Dialog.Root open={fullscreen} onOpenChange={setFullscreen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/75 backdrop-blur-sm" />
          <Dialog.Content className="fixed inset-4 z-50 flex flex-col overflow-hidden rounded-xl border border-hairline bg-app shadow-2xl outline-none">
            <div className="flex items-center justify-between border-b border-hairline bg-panel px-4 py-2.5">
              <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
                <Network className="h-4 w-4 text-optic" />
                游资动向一张图 · {data.trade_date}（{emotionHeader.stage_label} {emotionHeader.temperature}°）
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
                <FlowGraphSvg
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
