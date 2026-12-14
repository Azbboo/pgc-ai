"use client";

import { useEffect, useId, useRef, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import * as d3 from "d3";
import { Download, Maximize2, X } from "lucide-react";
import { exportSvgToPng } from "@/lib/svgExport";
import { getThemeColors, type ThemePalette } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { EchelonResponse, OpticTheme } from "@/types/terminal";

interface Props {
  treemap: EchelonResponse["treemap"];
  opticTheme: OpticTheme;
  onSelectSymbol: (symbol: string) => void;
}

interface LeafDatum {
  name: string;
  symbol?: string;
  value?: number;
  pct_chg?: number;
  drv_class?: string;
  children?: LeafDatum[];
}

interface HoverTile {
  x: number;
  y: number;
  name: string;
  symbol?: string;
  sectorName: string;
  pct: number;
  valueYi: number;
  drvTag: string;
  drvHex: string;
}

function heatGradientStops(pct: number, pal: ThemePalette, drvClass?: string): [string, string] {
  if (drvClass === "meta") return [pal.purpleRgba(0.72), pal.purpleRgba(0.56)];
  if (pct >= 9.5) return [pal.upRgba(0.94), pal.upRgba(0.8)];
  if (pct >= 5.0) return [pal.upRgba(0.72), pal.upRgba(0.56)];
  if (pct > 0) return [pal.upRgba(0.44), pal.upRgba(0.32)];
  if (pct <= -4.0) return [pal.downRgba(0.88), pal.downRgba(0.74)];
  return [pal.downRgba(0.56), pal.downRgba(0.42)];
}

function drvLabelInfo(pct: number, pal: ThemePalette, drvClass?: string): { tag: string; hex: string } {
  if (drvClass === "meta") return { tag: "玄学/热梗情绪", hex: pal.purple };
  if (pct >= 9.5) return { tag: "涨停领涨标", hex: pal.up };
  if (pct >= 5.0) return { tag: "主升强攻", hex: pal.upLight };
  if (pct > 0) return { tag: "红盘跟涨", hex: pal.gold };
  return { tag: "水下分歧", hex: pal.down };
}

function SectorTreemapCanvas({
  treemap,
  opticTheme,
  height,
  onSelectSymbol,
  svgOutRef,
}: {
  treemap: EchelonResponse["treemap"];
  opticTheme: OpticTheme;
  height: number;
  onSelectSymbol: (symbol: string) => void;
  svgOutRef?: React.MutableRefObject<SVGSVGElement | null>;
}) {
  const uid = useId().replace(/:/g, "");
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const [hover, setHover] = useState<HoverTile | null>(null);

  useEffect(() => {
    const wrap = wrapRef.current;
    const svgEl = svgRef.current;
    if (!wrap || !svgEl) return;

    const pal = getThemeColors(opticTheme, colorScheme);
    const isLight = pal.isLight;
    const borderCol = isLight ? "rgba(15,23,42,0.14)" : "rgba(148,163,184,0.16)";
    const groupBg = isLight ? "#eef2f7" : "#0b111c";
    const ink1 = pal.ink1;
    const ink2 = pal.ink2;

    const render = () => {
      const width = Math.max(420, wrap.clientWidth);
      const svg = d3.select(svgEl);
      svg.selectAll("*").remove();
      svg.attr("viewBox", `0 0 ${width} ${height}`).attr("width", width).attr("height", height);

      const defs = svg.append("defs");

      // Top glass specular sheen for tiles
      const tileGloss = defs
        .append("linearGradient")
        .attr("id", `tm-gloss-${uid}`)
        .attr("x1", "0%")
        .attr("y1", "0%")
        .attr("x2", "0%")
        .attr("y2", "100%");
      tileGloss.append("stop").attr("offset", "0%").attr("stop-color", "#ffffff").attr("stop-opacity", 0.18);
      tileGloss.append("stop").attr("offset", "35%").attr("stop-color", "#ffffff").attr("stop-opacity", 0.02);
      tileGloss.append("stop").attr("offset", "100%").attr("stop-color", "#000000").attr("stop-opacity", 0.12);

      const root = d3
        .hierarchy<LeafDatum>(treemap as unknown as LeafDatum)
        .sum((d) => Math.max(1, d.value || 0))
        .sort((a, b) => (b.value || 0) - (a.value || 0));

      const layoutRoot = d3
        .treemap<LeafDatum>()
        .size([width, height])
        .paddingOuter(4)
        .paddingTop(20)
        .paddingInner(3.5)
        .round(true)(root);

      // Sector group containers
      const groups = svg
        .selectAll("g.sector-group")
        .data(layoutRoot.children || [])
        .join("g")
        .attr("class", "sector-group");

      groups
        .append("rect")
        .attr("x", (d) => d.x0)
        .attr("y", (d) => d.y0)
        .attr("width", (d) => Math.max(0, d.x1 - d.x0))
        .attr("height", (d) => Math.max(0, d.y1 - d.y0))
        .attr("rx", 6)
        .attr("fill", groupBg)
        .attr("stroke", borderCol)
        .attr("stroke-width", 1);

      groups
        .append("text")
        .attr("x", (d) => d.x0 + 7)
        .attr("y", (d) => d.y0 + 13.5)
        .attr("fill", ink1)
        .attr("font-size", "10.5px")
        .attr("font-weight", "650")
        .text((d) => (d.x1 - d.x0 > 64 ? d.data.name : ""));

      groups
        .append("text")
        .attr("x", (d) => d.x1 - 7)
        .attr("y", (d) => d.y0 + 13.5)
        .attr("text-anchor", "end")
        .attr("fill", ink2)
        .attr("font-family", "'JetBrains Mono', monospace")
        .attr("font-size", "9.5px")
        .text((d) => (d.x1 - d.x0 > 125 ? `${(d.value || 0).toFixed(0)}亿` : ""));

      const leafData = layoutRoot.leaves();

      // Create per-tile vertical gradients
      leafData.forEach((d, idx) => {
        const [topCol, botCol] = heatGradientStops(d.data.pct_chg || 0, pal, d.data.drv_class);
        const lg = defs
          .append("linearGradient")
          .attr("id", `tm-tile-${uid}-${idx}`)
          .attr("x1", "0%")
          .attr("y1", "0%")
          .attr("x2", "0%")
          .attr("y2", "100%");
        lg.append("stop").attr("offset", "0%").attr("stop-color", topCol);
        lg.append("stop").attr("offset", "100%").attr("stop-color", botCol);
      });

      const updateHover = (evt: MouseEvent, d: d3.HierarchyRectangularNode<LeafDatum>) => {
        const bounds = wrap.getBoundingClientRect();
        const pct = d.data.pct_chg || 0;
        const drv = drvLabelInfo(pct, pal, d.data.drv_class);
        setHover({
          x: evt.clientX - bounds.left,
          y: evt.clientY - bounds.top,
          name: d.data.name,
          symbol: d.data.symbol,
          sectorName: d.parent?.data.name || "主线板块",
          pct,
          valueYi: d.data.value || 0,
          drvTag: drv.tag,
          drvHex: drv.hex,
        });
      };

      // Leaf stock tiles
      const leaves = svg
        .selectAll<SVGGElement, d3.HierarchyRectangularNode<LeafDatum>>("g.leaf")
        .data(leafData)
        .join("g")
        .attr("class", "leaf")
        .attr("transform", (d) => `translate(${d.x0},${d.y0})`)
        .style("cursor", (d) => (d.data.symbol ? "pointer" : "default"))
        .style("transition", "opacity 140ms ease")
        .on("mouseenter", function (evt: MouseEvent, d) {
          leaves.style("opacity", (o) => (o === d ? 1 : 0.78));
          d3.select(this)
            .select("rect.tile-bg")
            .attr("stroke", "#38bdf8")
            .attr("stroke-width", 1.75);
          updateHover(evt, d);
        })
        .on("mousemove", (evt: MouseEvent, d) => {
          updateHover(evt, d);
        })
        .on("mouseleave", function () {
          leaves.style("opacity", 1);
          d3.select(this)
            .select("rect.tile-bg")
            .attr("stroke", "rgba(255,255,255,0.16)")
            .attr("stroke-width", 0.8);
          setHover(null);
        })
        .on("click", (_evt, d) => {
          if (d.data.symbol) onSelectSymbol(d.data.symbol);
        })
        .on("contextmenu", (evt: MouseEvent, d) => {
          if (!d.data.symbol) return;
          evt.preventDefault();
          openStockContextMenu({
            x: evt.clientX,
            y: evt.clientY,
            symbol: d.data.symbol,
            name: d.data.name,
          });
        });

      leaves
        .append("rect")
        .attr("class", "tile-bg")
        .attr("width", (d) => Math.max(0, d.x1 - d.x0))
        .attr("height", (d) => Math.max(0, d.y1 - d.y0))
        .attr("rx", 4.5)
        .attr("fill", (_d, i) => `url(#tm-tile-${uid}-${i})`)
        .attr("stroke", "rgba(255,255,255,0.16)")
        .attr("stroke-width", 0.8);

      // Subtle glossy top overlay
      leaves
        .append("rect")
        .attr("width", (d) => Math.max(0, d.x1 - d.x0))
        .attr("height", (d) => Math.max(0, d.y1 - d.y0))
        .attr("rx", 4.5)
        .attr("fill", `url(#tm-gloss-${uid})`)
        .style("pointer-events", "none");

      // Crisp top specular edge
      leaves
        .append("line")
        .attr("x1", 3)
        .attr("x2", (d) => Math.max(3, d.x1 - d.x0 - 3))
        .attr("y1", 1)
        .attr("y2", 1)
        .attr("stroke", "rgba(255,255,255,0.28)")
        .attr("stroke-width", 0.9)
        .style("pointer-events", "none");

      leaves
        .append("text")
        .attr("x", 6)
        .attr("y", 16)
        .attr("fill", "#ffffff")
        .attr("font-size", "11px")
        .attr("font-weight", "700")
        .style("text-shadow", "0 1px 2px rgba(0,0,0,0.45)")
        .text((d) => (d.x1 - d.x0 > 50 && d.y1 - d.y0 > 22 ? d.data.name : ""));

      leaves
        .append("text")
        .attr("x", 6)
        .attr("y", 30)
        .attr("fill", "rgba(255,255,255,0.92)")
        .attr("font-family", "'JetBrains Mono', monospace")
        .attr("font-size", "10px")
        .attr("font-weight", "600")
        .text((d) => {
          if (d.x1 - d.x0 <= 52 || d.y1 - d.y0 <= 35) return "";
          const p = d.data.pct_chg || 0;
          return `${p >= 0 ? "+" : ""}${p.toFixed(2)}%`;
        });
    };

    render();
    const ro = new ResizeObserver(render);
    ro.observe(wrap);
    return () => {
      ro.disconnect();
      d3.select(svgEl).selectAll("*").remove();
    };
  }, [treemap, opticTheme, colorScheme, height, onSelectSymbol, openStockContextMenu, uid]);

  return (
    <div ref={wrapRef} className="relative w-full overflow-x-auto">
      <svg
        ref={(el) => {
          svgRef.current = el;
          if (svgOutRef) svgOutRef.current = el;
        }}
        className="block w-full min-w-[420px]"
      />

      {hover && (
        <div
          className="pgc-chart-tooltip pointer-events-none absolute z-30 w-56 rounded-lg px-2.5 py-2 text-[11px]"
          style={{
            left: Math.max(8, Math.min((wrapRef.current?.clientWidth || 420) - 236, hover.x + 14)),
            top: Math.max(8, Math.min(height - 96, hover.y - 16)),
          }}
        >
          <div className="flex items-center justify-between gap-2">
            <div className="min-w-0 truncate">
              <span className="font-bold text-ink1">{hover.name}</span>
              {hover.symbol && (
                <span className="font-mono-num ml-1.5 text-[10px] text-ink2">
                  {hover.symbol.split(".")[0]}
                </span>
              )}
            </div>
            <span
              className={`font-mono-num shrink-0 text-xs font-bold ${
                hover.pct >= 0 ? "text-up" : "text-down"
              }`}
            >
              {hover.pct >= 0 ? "+" : ""}
              {hover.pct.toFixed(2)}%
            </span>
          </div>
          <div className="mt-1.5 flex items-center justify-between text-[10px]">
            <span className="text-ink2">所属主线 · {hover.sectorName}</span>
            <span className="font-mono-num font-semibold text-gold">{hover.valueYi.toFixed(1)}亿</span>
          </div>
          <div className="mt-1.5 flex items-center justify-between border-t border-hairline/70 pt-1 text-[10px]">
            <span
              className="inline-flex items-center gap-1 font-semibold"
              style={{ color: hover.drvHex }}
            >
              <span
                className="h-1.5 w-1.5 rounded-full"
                style={{ backgroundColor: hover.drvHex }}
              />
              {hover.drvTag}
            </span>
            <span className="text-ink2">左键看图 · 右键菜单</span>
          </div>
        </div>
      )}
    </div>
  );
}

/** Optical Darkroom Sector Turnover (Area) x Intensity (A-Share Red/Green Heat) Nested Heatmap. */
export function SectorTreemapChart({ treemap, opticTheme, onSelectSymbol }: Props) {
  const [expanded, setExpanded] = useState(false);
  const inlineSvgRef = useRef<SVGSVGElement | null>(null);
  const modalSvgRef = useRef<SVGSVGElement | null>(null);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const handleExport = async (svgEl: SVGSVGElement | null) => {
    const bg = opticTheme === "daylight" ? "#f8fafc" : "#080c14";
    const ok = await exportSvgToPng(
      svgEl,
      `PGC-AI-板块强弱热力图-${new Date().toISOString().slice(0, 10)}.png`,
      bg
    );
    pushToast(
      ok
        ? { title: "已导出高清板块热力图", tone: "success" }
        : { title: "导出失败，请稍后重试", tone: "warn" }
    );
  };

  return (
    <div className="relative">
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[10px] text-ink2">
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-sm bg-up" />
            涨停/强攻
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-sm bg-down" />
            水下分歧
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-sm bg-purpleWarn" />
            玄学热梗
          </span>
        </div>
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

      <SectorTreemapCanvas
        treemap={treemap}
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
                  板块成交额 × 涨跌强弱全景热力图
                </Dialog.Title>
                <Dialog.Description className="text-[11px] text-ink2">
                  色块面积代表成交权重，红深代表主升涨停，左键看 K 线、右键弹出操盘菜单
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
            <SectorTreemapCanvas
              treemap={treemap}
              opticTheme={opticTheme}
              height={480}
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
