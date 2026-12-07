"use client";

import { useMemo, type RefObject } from "react";
import { linkHorizontal } from "d3";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  FlowCapitalNode,
  FlowLinkItem,
  FlowStockNode,
  FlowThemeNode,
  OpticTheme,
} from "@/types/terminal";
import {
  authShortTag,
  capAccentColor,
  fmtWanShort,
  linkStyle,
  paletteForFlowTheme,
  tierColor,
} from "./hotmoneyFlowUtils";

export interface HotmoneyFlowGraphSvgProps {
  capNodes: FlowCapitalNode[];
  themeNodes: FlowThemeNode[];
  stockNodes: FlowStockNode[];
  links: FlowLinkItem[];
  opticTheme: OpticTheme;
  svgRef: RefObject<SVGSVGElement | null>;
  hoverId: string | null;
  setHoverId: (id: string | null) => void;
  hoverLink: FlowLinkItem | null;
  setHoverLink: (lnk: FlowLinkItem | null) => void;
  onSelectStock: (symbol: string) => void;
  onSelectCapital: (traderName: string) => void;
}

export function HotmoneyFlowGraphSvg({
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
}: HotmoneyFlowGraphSvgProps) {
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const pal = paletteForFlowTheme(opticTheme, colorScheme);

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
        const d = curve({ source: [src.x + src.w, src.cy], target: [dst.x, dst.cy] });
        const width = Math.max(1.6, Math.min(7.5, Math.sqrt(Math.max(r.amount_wan, 100)) * 0.065));
        return { ...r, path: d || "", width };
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);

    const rightRibbons = Array.from(thmStkAgg.values())
      .map((r) => {
        const src = thmMap.get(r.theme_id);
        const dst = stkMap.get(r.stock_id);
        if (!src || !dst) return null;
        const d = curve({ source: [src.x + src.w, src.cy], target: [dst.x, dst.cy] });
        const width = Math.max(1.6, Math.min(7.5, Math.sqrt(Math.max(r.amount_wan, 100)) * 0.065));
        return { ...r, path: d || "", width };
      })
      .filter((x): x is NonNullable<typeof x> => x !== null);

    return { W, H, col1X, col2X, col3X, colW, capMap, thmMap, stkMap, leftRibbons, rightRibbons };
  }, [capNodes, themeNodes, stockNodes, links]);

  const activeSet = useMemo(() => {
    if (!hoverId && !hoverLink) return null;
    const ids = new Set<string>();
    const activeLinks = links.filter((l) => {
      if (hoverLink) {
        return (
          l.id === hoverLink.id ||
          (l.capital_id === hoverLink.capital_id && l.stock_id === hoverLink.stock_id)
        );
      }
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
      style={{
        backgroundColor: pal.bg,
        fontFamily: "'Plus Jakarta Sans', 'PingFang SC', 'Microsoft YaHei', sans-serif",
      }}
    >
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

      {/* Column 1: Capital Camps */}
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

      {/* Column 2: Themes */}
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
              <text x={x + w - 8} y={y + 20} textAnchor="end" fill={tCol} fontSize="10" fontWeight="700">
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
              <text x={x + 12} y={y + 50} fill={pal.ink2} fontSize="9.2" fontFamily="'JetBrains Mono', monospace">
                5日 {item.cum_5d_pct >= 0 ? "+" : ""}
                {item.cum_5d_pct.toFixed(1)}% · 10日 {item.cum_10d_pct >= 0 ? "+" : ""}
                {item.cum_10d_pct.toFixed(1)}%
              </text>
            </g>
          );
        })}
      </g>

      {/* Column 3: Listed Stocks */}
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
