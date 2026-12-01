"use client";

import { useEffect, useId, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import * as d3 from "d3";
import { Download, Maximize2, X } from "lucide-react";
import { safeDiv } from "@/lib/formatters";
import { exportSvgToPng } from "@/lib/svgExport";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { EchelonResponse, OpticTheme } from "@/types/terminal";

interface Props {
  sankey: EchelonResponse["sankey"];
  opticTheme: OpticTheme;
  onSelectSymbol: (symbol: string) => void;
}

const TONE_HEX: Record<string, string> = {
  up: "#f23645",
  gold: "#f59e0b",
  optic: "#38bdf8",
  purple: "#c084fc",
  down: "#089981",
};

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

function CapitalSankeyCanvas({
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
  const [hover, setHover] = useState<HoverCardState | null>(null);

  useEffect(() => {
    const wrap = wrapRef.current;
    const svgEl = svgRef.current;
    if (!wrap || !svgEl || sankey.nodes.length === 0) return;

    const isLight = opticTheme === "daylight";
    const textPrimary = isLight ? "#0f172a" : "#f1f5f9";
    const textMuted = isLight ? "#64748b" : "#94a3b8";
    const gridStroke = isLight ? "rgba(15,23,42,0.055)" : "rgba(148,163,184,0.065)";
    const pillBg = isLight ? "rgba(241,245,249,0.9)" : "rgba(15,23,42,0.72)";
    const pillStroke = isLight ? "rgba(15,23,42,0.1)" : "rgba(148,163,184,0.18)";

    const render = () => {
      const width = Math.max(480, wrap.clientWidth);
      const svg = d3.select(svgEl);
      svg.selectAll("*").remove();
      svg.attr("viewBox", `0 0 ${width} ${height}`).attr("width", width).attr("height", height);

      const defs = svg.append("defs");

      // Subtle optical darkroom radial backdrop
      const bgGrad = defs
        .append("radialGradient")
        .attr("id", `sk-bg-${uid}`)
        .attr("cx", "50%")
        .attr("cy", "45%")
        .attr("r", "65%");
      bgGrad
        .append("stop")
        .attr("offset", "0%")
        .attr("stop-color", isLight ? "#f8fafc" : "#111927");
      bgGrad
        .append("stop")
        .attr("offset", "100%")
        .attr("stop-color", isLight ? "#f1f5f9" : "#080c14");

      // Specular vertical sheen for node bars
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

      // Background plate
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

      // Subtle vertical column guide hairlines
      colXs.forEach((cx, idx) => {
        const lx = idx === 2 ? cx + nodeW / 2 : cx + nodeW / 2;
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
        const relX = evt.clientX - bounds.left;
        const relY = evt.clientY - bounds.top;
        setHover({ ...card, x: relX, y: relY });
      };

      // Curved gradient ribbons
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

        const srcColor = TONE_HEX[src.tone] || "#38bdf8";
        const tgtColor = TONE_HEX[tgt.tone] || srcColor;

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
        const nodeColor = TONE_HEX[node.tone] || "#38bdf8";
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

        // Base color bar
        g.append("rect")
          .attr("x", node.x)
          .attr("y", node.y)
          .attr("width", nodeW)
          .attr("height", node.h)
          .attr("rx", 3.5)
          .attr("fill", nodeColor);

        // Specular sheen overlay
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

        // Subtle label backing pill for mid-column readability over crossing ribbons
        if (node.col === 1) {
          const estW = Math.min(130, node.label.length * 10.5 + 14);
          g.append("rect")
            .attr("x", textX - 4)
            .attr("y", midY - 9)
            .attr("width", estW)
            .attr("height", 18)
            .attr("rx", 4)
            .attr("fill", pillBg)
            .attr("stroke", pillStroke)
            .attr("stroke-width", 0.75);
        }

        g.append("text")
          .attr("x", textX)
          .attr("y", midY)
          .attr("dy", "0.35em")
          .attr("text-anchor", anchor)
          .attr("fill", textPrimary)
          .attr("font-size", "11px")
          .attr("font-weight", node.col === 2 ? "650" : "550")
          .text(node.label);

        // Compact numeric volume tag for wide nodes
        if (node.h >= 24 && node.col !== 1) {
          const subX = isRight ? node.x - 8 : node.x + nodeW + 8;
          g.append("text")
            .attr("x", subX)
            .attr("y", midY + 11)
            .attr("text-anchor", anchor)
            .attr("fill", textMuted)
            .attr("font-family", "'JetBrains Mono', monospace")
            .attr("font-size", "9.5px")
            .text(`${node.val.toFixed(0)}亿`);
        }
      }
    };

    render();
    const ro = new ResizeObserver(render);
    ro.observe(wrap);
    return () => {
      ro.disconnect();
      d3.select(svgEl).selectAll("*").remove();
    };
  }, [sankey, opticTheme, height, onSelectSymbol, openStockContextMenu, uid]);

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
            <span
              className="h-2 w-2 shrink-0 rounded-full"
              style={{ backgroundColor: hover.toneHex }}
            />
            <span className="truncate font-bold text-ink1">{hover.title}</span>
          </div>
          <div className="mt-1 flex items-baseline justify-between gap-2">
            <span className="text-[10px] text-ink2">资金体量</span>
            <span className="font-mono-num text-xs font-bold text-gold">
              {hover.amountYi.toFixed(1)} 亿
              {hover.sharePct !== undefined && (
                <span className="ml-1 text-[10px] font-normal text-ink2">
                  ({hover.sharePct.toFixed(0)}%)
                </span>
              )}
            </span>
          </div>
          <div className="mt-1 border-t border-hairline/70 pt-1 text-[10px] text-ink2">
            {hover.subtitle}
          </div>
        </div>
      )}
    </div>
  );
}

/** Optical Darkroom 3-Level Capital Siphon Flow Chart (Sources -> Mainline Themes -> Core Stocks). */
export function CapitalSankeyChart({ sankey, opticTheme, onSelectSymbol }: Props) {
  const [expanded, setExpanded] = useState(false);
  const inlineSvgRef = useRef<SVGSVGElement | null>(null);
  const modalSvgRef = useRef<SVGSVGElement | null>(null);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const handleExport = async (svgEl: SVGSVGElement | null) => {
    const bg = opticTheme === "daylight" ? "#f8fafc" : "#080c14";
    const ok = await exportSvgToPng(svgEl, `PGC-AI-主力资金流向-${new Date().toISOString().slice(0, 10)}.png`, bg);
    pushToast(
      ok
        ? { title: "已导出高清资金流向图", tone: "success" }
        : { title: "导出失败，请稍后重试", tone: "warn" }
    );
  };

  return (
    <div className="relative">
      <div className="mb-1.5 flex items-center justify-between gap-2 text-[10.5px] text-ink2">
        <span>悬停链路看资金占比 · 右键股票呼出快捷菜单</span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => handleExport(inlineSvgRef.current)}
            className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle/60 px-1.5 py-0.5 text-[10px] text-ink2 transition-colors hover:border-optic/50 hover:text-ink1"
            title="导出高清图片"
          >
            <Download className="h-3 w-3" />
            存图
          </button>
          <button
            type="button"
            onClick={() => setExpanded(true)}
            className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle/60 px-1.5 py-0.5 text-[10px] text-ink2 transition-colors hover:border-optic/50 hover:text-ink1"
            title="全屏放大查看"
          >
            <Maximize2 className="h-3 w-3" />
            放大
          </button>
        </div>
      </div>

      <CapitalSankeyCanvas
        sankey={sankey}
        opticTheme={opticTheme}
        height={310}
        onSelectSymbol={onSelectSymbol}
        svgOutRef={inlineSvgRef}
      />

      <Dialog.Root open={expanded} onOpenChange={setExpanded}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm" />
          <Dialog.Content className="pgc-pop-in glass-surface fixed left-1/2 top-1/2 z-50 w-[min(1080px,95vw)] -translate-x-1/2 -translate-y-1/2 rounded-xl border border-lineStrong p-4 shadow-2xl">
            <div className="mb-3 flex items-center justify-between gap-2 border-b border-hairline pb-2.5">
              <div>
                <Dialog.Title className="text-sm font-bold text-ink1">
                  主力资金流向全景图（资金来源 ➔ 核心主线 ➔ 前排龙头）
                </Dialog.Title>
                <Dialog.Description className="text-[11px] text-ink2">
                  点击右侧龙头直达 K 线看盘，右键可直接加入自选、对比或进入盲盘训练
                </Dialog.Description>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => handleExport(modalSvgRef.current)}
                  className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-1 text-xs text-ink1 hover:border-optic/60"
                >
                  <Download className="h-3.5 w-3.5 text-optic" />
                  导出 2x 高清图
                </button>
                <Dialog.Close asChild>
                  <button
                    type="button"
                    aria-label="关闭放大视图"
                    className="rounded-md p-1.5 text-ink2 hover:bg-subtle hover:text-ink1"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </Dialog.Close>
              </div>
            </div>
            <CapitalSankeyCanvas
              sankey={sankey}
              opticTheme={opticTheme}
              height={470}
              onSelectSymbol={(sym) => {
                setExpanded(false);
                onSelectSymbol(sym);
              }}
              svgOutRef={modalSvgRef}
            />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
