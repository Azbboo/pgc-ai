"use client";

import { useEffect, useId, useRef, useState } from "react";
import * as d3 from "d3";
import { sankeyLabelColors } from "./echelonPalette";
import { safeDiv } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { EchelonResponse, OpticTheme } from "@/types/terminal";

const COL_TITLES = ["资金来源", "核心主线", "前排龙头"] as const;

interface HoverCardState {
  kind: "link" | "node";
  x: number;
  y: number;
  title: string;
  subtitle: string;
  amountYi: number;
  sharePct?: number;
  toneHex: string;
  isStock?: boolean;
}

export function CapitalSankeyCanvas({
  sankey,
  opticTheme,
  height,
  onSelectSymbol,
  svgOutRef,
}: {
  sankey: EchelonResponse["sankey"];
  opticTheme: OpticTheme;
  height: number;
  onSelectSymbol: (symbol: string) => void;
  svgOutRef?: React.MutableRefObject<SVGSVGElement | null>;
}) {
  const uid = useId().replace(/:/g, "");
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const [hover, setHover] = useState<HoverCardState | null>(null);

  useEffect(() => {
    const wrap = wrapRef.current;
    const svgEl = svgRef.current;
    if (!wrap || !svgEl || sankey.nodes.length === 0) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const toneHex: Record<string, string> = {
      up: pal.up,
      gold: pal.gold,
      optic: pal.optic,
      purple: pal.purple,
      down: pal.down,
    };
    const isLight = pal.isLight;
    const labelColors = sankeyLabelColors(pal);
    const textMuted = pal.ink2;
    const gridStroke = pal.grid;
    const pillStroke = pal.pillStroke;

    const render = () => {
      const width = Math.max(480, wrap.clientWidth);
      const svg = d3.select(svgEl);
      svg.selectAll("*").remove();
      svg.attr("viewBox", `0 0 ${width} ${height}`).attr("width", width).attr("height", height);

      const defs = svg.append("defs");

      const bgGrad = defs
        .append("radialGradient")
        .attr("id", `sk-bg-${uid}`)
        .attr("cx", "50%")
        .attr("cy", "45%")
        .attr("r", "65%");
      bgGrad.append("stop").attr("offset", "0%").attr("stop-color", pal.chartBg);
      bgGrad.append("stop").attr("offset", "100%").attr("stop-color", pal.bgApp);

      const sheen = defs
        .append("linearGradient")
        .attr("id", `sk-sheen-${uid}`)
        .attr("x1", "0%")
        .attr("y1", "0%")
        .attr("x2", "100%")
        .attr("y2", "0%");
      sheen.append("stop").attr("offset", "0%").attr("stop-color", "#ffffff").attr("stop-opacity", 0.32);
      sheen.append("stop").attr("offset", "45%").attr("stop-color", "#ffffff").attr("stop-opacity", 0.04);
      sheen.append("stop").attr("offset", "100%").attr("stop-color", "#000000").attr("stop-opacity", 0.16);

      svg
        .append("rect")
        .attr("x", 0)
        .attr("y", 0)
        .attr("width", width)
        .attr("height", height)
        .attr("rx", 8)
        .attr("fill", `url(#sk-bg-${uid})`);

      const padX = 16;
      const topHeaderH = 26;
      const padBottom = 14;
      const nodeW = 12;
      const colXs = [padX, Math.round(width / 2 - nodeW / 2), width - padX - nodeW];

      colXs.forEach((cx, idx) => {
        const lx = cx + nodeW / 2;
        svg
          .append("line")
          .attr("x1", lx)
          .attr("x2", lx)
          .attr("y1", topHeaderH)
          .attr("y2", height - padBottom)
          .attr("stroke", gridStroke)
          .attr("stroke-dasharray", "3 3");

        const align = idx === 0 ? "start" : idx === 1 ? "middle" : "end";
        const tx = idx === 0 ? padX : idx === 1 ? width / 2 : width - padX;
        svg
          .append("text")
          .attr("x", tx)
          .attr("y", 16)
          .attr("text-anchor", align)
          .attr("fill", textMuted)
          .attr("font-size", "10px")
          .attr("font-weight", "600")
          .text(COL_TITLES[idx]);
      });

      const inSum = new Map<string, number>();
      const outSum = new Map<string, number>();
      for (const l of sankey.links) {
        outSum.set(l.source, (outSum.get(l.source) || 0) + l.value);
        inSum.set(l.target, (inSum.get(l.target) || 0) + l.value);
      }

      interface PosNode {
        id: string;
        label: string;
        col: number;
        tone: string;
        symbol?: string;
        val: number;
        x: number;
        y: number;
        h: number;
        outOffset: number;
        inOffset: number;
      }

      const posMap = new Map<string, PosNode>();
      for (let col = 0; col <= 2; col++) {
        const colNodes = sankey.nodes.filter((n) => n.col === col);
        const vals = colNodes.map((n) => Math.max(10, outSum.get(n.id) || 0, inSum.get(n.id) || 0));
        const totalVal = vals.reduce((a, b) => a + b, 0) || 1;
        const gap = 11;
        const availH = Math.max(100, height - topHeaderH - padBottom - gap * Math.max(0, colNodes.length - 1));
        let curY = topHeaderH + 4;
        colNodes.forEach((n, idx) => {
          const h = Math.max(16, (vals[idx] / totalVal) * availH);
          posMap.set(n.id, {
            ...n,
            val: vals[idx],
            x: colXs[col],
            y: curY,
            h,
            outOffset: 0,
            inOffset: 0,
          });
          curY += h + gap;
        });
      }

      const updateTooltipPos = (evt: MouseEvent, card: Omit<HoverCardState, "x" | "y">) => {
        const bounds = wrap.getBoundingClientRect();
        setHover({ ...card, x: evt.clientX - bounds.left, y: evt.clientY - bounds.top });
      };

      const linkGroup = svg.append("g").attr("fill", "none");
      const linkEntries: Array<{
        el: d3.Selection<SVGPathElement, unknown, null, undefined>;
        src: string;
        tgt: string;
      }> = [];

      sankey.links.forEach((lk, idx) => {
        const src = posMap.get(lk.source);
        const tgt = posMap.get(lk.target);
        if (!src || !tgt) return;

        const lhSrc = (lk.value / Math.max(1, src.val)) * src.h;
        const lhTgt = (lk.value / Math.max(1, tgt.val)) * tgt.h;
        const strokeW = Math.max(2.5, (lhSrc + lhTgt) / 2);

        const x0 = src.x + nodeW;
        const y0 = src.y + src.outOffset + lhSrc / 2;
        const x1 = tgt.x;
        const y1 = tgt.y + tgt.inOffset + lhTgt / 2;
        src.outOffset += lhSrc;
        tgt.inOffset += lhTgt;

        const srcColor = toneHex[src.tone] || pal.optic;
        const tgtColor = toneHex[tgt.tone] || srcColor;

        const gradId = `sk-lnk-${uid}-${idx}`;
        const lg = defs
          .append("linearGradient")
          .attr("id", gradId)
          .attr("gradientUnits", "userSpaceOnUse")
          .attr("x1", x0)
          .attr("y1", y0)
          .attr("x2", x1)
          .attr("y2", y1);
        lg.append("stop").attr("offset", "0%").attr("stop-color", srcColor);
        lg.append("stop").attr("offset", "100%").attr("stop-color", tgtColor);

        const c1x = x0 + (x1 - x0) * 0.48;
        const c2x = x0 + (x1 - x0) * 0.52;
        const pathD = `M ${x0} ${y0} C ${c1x} ${y0}, ${c2x} ${y1}, ${x1} ${y1}`;

        const p = linkGroup
          .append("path")
          .attr("d", pathD)
          .attr("stroke", `url(#${gradId})`)
          .attr("stroke-width", strokeW)
          .attr("stroke-opacity", isLight ? 0.32 : 0.34)
          .attr("stroke-linecap", "butt")
          .style("cursor", tgt.symbol ? "pointer" : "default")
          .style("transition", "stroke-opacity 150ms ease")
          .on("mouseenter", (evt: MouseEvent) => {
            for (const entry of linkEntries) {
              entry.el.attr("stroke-opacity", entry.el === p ? 0.82 : 0.08);
            }
            const sharePct = safeDiv(lk.value, src.val, 0) * 100;
            updateTooltipPos(evt, {
              kind: "link",
              title: `${src.label} ➔ ${tgt.label}`,
              subtitle: tgt.symbol ? `指向个股 ${tgt.symbol.split(".")[0]} · 点击看 K 线` : "资金流向链路",
              amountYi: lk.value,
              sharePct,
              toneHex: srcColor,
              isStock: Boolean(tgt.symbol),
            });
          })
          .on("mousemove", (evt: MouseEvent) => {
            const sharePct = safeDiv(lk.value, src.val, 0) * 100;
            updateTooltipPos(evt, {
              kind: "link",
              title: `${src.label} ➔ ${tgt.label}`,
              subtitle: tgt.symbol ? `指向个股 ${tgt.symbol.split(".")[0]} · 点击看 K 线` : "资金流向链路",
              amountYi: lk.value,
              sharePct,
              toneHex: srcColor,
              isStock: Boolean(tgt.symbol),
            });
          })
          .on("mouseleave", () => {
            for (const entry of linkEntries) {
              entry.el.attr("stroke-opacity", isLight ? 0.32 : 0.34);
            }
            setHover(null);
          })
          .on("click", () => {
            if (tgt.symbol) onSelectSymbol(tgt.symbol);
          });

        linkEntries.push({ el: p, src: lk.source, tgt: lk.target });
      });

      const nodeGroup = svg.append("g");
      for (const node of posMap.values()) {
        const nodeColor = toneHex[node.tone] || pal.optic;
        const g = nodeGroup
          .append("g")
          .style("cursor", node.symbol ? "pointer" : "default")
          .on("mouseenter", (evt: MouseEvent) => {
            for (const lp of linkEntries) {
              const hit = lp.src === node.id || lp.tgt === node.id;
              lp.el.attr("stroke-opacity", hit ? 0.82 : 0.08);
            }
            updateTooltipPos(evt, {
              kind: "node",
              title: node.label,
              subtitle: node.symbol
                ? `${node.symbol.split(".")[0]} · 左键看图 / 右键快捷菜单`
                : `${COL_TITLES[node.col]}汇聚节点`,
              amountYi: node.val,
              toneHex: nodeColor,
              isStock: Boolean(node.symbol),
            });
          })
          .on("mousemove", (evt: MouseEvent) => {
            updateTooltipPos(evt, {
              kind: "node",
              title: node.label,
              subtitle: node.symbol
                ? `${node.symbol.split(".")[0]} · 左键看图 / 右键快捷菜单`
                : `${COL_TITLES[node.col]}汇聚节点`,
              amountYi: node.val,
              toneHex: nodeColor,
              isStock: Boolean(node.symbol),
            });
          })
          .on("mouseleave", () => {
            for (const lp of linkEntries) {
              lp.el.attr("stroke-opacity", isLight ? 0.32 : 0.34);
            }
            setHover(null);
          })
          .on("click", () => {
            if (node.symbol) onSelectSymbol(node.symbol);
          })
          .on("contextmenu", (evt: MouseEvent) => {
            if (!node.symbol) return;
            evt.preventDefault();
            openStockContextMenu({
              x: evt.clientX,
              y: evt.clientY,
              symbol: node.symbol,
              name: node.label,
            });
          });

        g.append("rect")
          .attr("x", node.x)
          .attr("y", node.y)
          .attr("width", nodeW)
          .attr("height", node.h)
          .attr("rx", 3.5)
          .attr("fill", nodeColor);

        g.append("rect")
          .attr("x", node.x)
          .attr("y", node.y)
          .attr("width", nodeW)
          .attr("height", node.h)
          .attr("rx", 3.5)
          .attr("fill", `url(#sk-sheen-${uid})`);

        const isRight = node.col === 2;
        const textX = isRight ? node.x - 8 : node.x + nodeW + 8;
        const anchor = isRight ? "end" : "start";
        const midY = node.y + node.h / 2;

        const showAmount = node.h >= 24 && node.col !== 1;
        const labels = g.append("g").attr("text-anchor", anchor);
        labels.append("text")
          .attr("x", textX)
          .attr("y", showAmount ? midY - 6 : midY)
          .attr("dy", "0.35em")
          .attr("fill", labelColors.name)
          .attr("font-size", "11px")
          .attr("font-weight", node.col === 2 ? "650" : "550")
          .text(node.label);

        if (showAmount) {
          labels.append("text")
            .attr("x", textX)
            .attr("y", midY + 10)
            .attr("fill", labelColors.amount)
            .attr("font-family", "'JetBrains Mono', monospace")
            .attr("font-size", "9.5px")
            .text(node.val.toFixed(0) + "亿");
        }

        const box = labels.node()!.getBBox();
        labels.insert("rect", ":first-child")
          .attr("x", box.x - 4)
          .attr("y", box.y - 2)
          .attr("width", box.width + 8)
          .attr("height", box.height + 4)
          .attr("rx", 4)
          .attr("fill", labelColors.fill)
          .attr("stroke", pillStroke)
          .attr("stroke-width", 0.75);
      }
    };

    render();
    const ro = new ResizeObserver(render);
    ro.observe(wrap);
    return () => {
      ro.disconnect();
      d3.select(svgEl).selectAll("*").remove();
    };
  }, [sankey, opticTheme, colorScheme, visualStyle, height, onSelectSymbol, openStockContextMenu, uid]);

  return (
    <div ref={wrapRef} className="relative w-full overflow-x-auto">
      <svg
        ref={(el) => {
          svgRef.current = el;
          if (svgOutRef) svgOutRef.current = el;
        }}
        className="block w-full min-w-[480px]"
      />

      {hover && (
        <div
          className="pgc-chart-tooltip pointer-events-none absolute z-30 w-56 rounded-lg px-2.5 py-2 text-[11px]"
          style={{
            left: Math.max(8, Math.min((wrapRef.current?.clientWidth || 480) - 236, hover.x + 14)),
            top: Math.max(8, Math.min(height - 86, hover.y - 16)),
          }}
        >
          <div className="flex items-center gap-1.5">
            <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: hover.toneHex }} />
            <span className="truncate font-bold text-ink1">{hover.title}</span>
          </div>
          <div className="mt-1 flex items-baseline justify-between gap-2">
            <span className="text-[10px] text-ink2">资金体量</span>
            <span className="font-mono-num text-xs font-bold text-gold">
              {hover.amountYi.toFixed(1)} 亿
              {hover.sharePct !== undefined && (
                <span className="ml-1 text-[10px] font-normal text-ink2">({hover.sharePct.toFixed(0)}%)</span>
              )}
            </span>
          </div>
          <div className="mt-1 border-t border-hairline/70 pt-1 text-[10px] text-ink2">{hover.subtitle}</div>
        </div>
      )}
    </div>
  );
}
