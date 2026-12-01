"use client";

import { useId, useMemo, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Download, Filter, Maximize2, Plus, Sparkles, X } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { OpticTheme, StrategyArenaPickItem, StrategyQuadrantSpec } from "@/types/terminal";

interface ScreenerQuadrantChartProps {
  items: StrategyArenaPickItem[];
  quadrant: StrategyQuadrantSpec;
  strategyName: string;
  opticTheme: OpticTheme;
  inPoolSet: Set<string>;
  tall?: boolean;
  onSelectStock: (symbol: string) => void;
  onAddBattlePlan: (symbol: string) => void;
}

interface LabelBox {
  x: number;
  y: number;
  w: number;
  h: number;
  textX: number;
  textY: number;
  anchor: "middle" | "start" | "end";
  edgeX: number;
  edgeY: number;
}

interface PlacedNode {
  item: StrategyArenaPickItem;
  rank: number;
  cx: number;
  cy: number;
  r: number;
  labelBox: LabelBox | null;
}

/** Deterministic bubble separation + greedy bounding-box label placement with hairline leader anchors. */
function layoutNonOverlappingNodes(
  rawNodes: Array<{ item: StrategyArenaPickItem; rank: number; cx: number; cy: number; r: number }>,
  bounds: { minX: number; maxX: number; minY: number; maxY: number },
  maxLabels: number
): PlacedNode[] {
  const pts = rawNodes.map((n) => ({ ...n }));

  for (let iter = 0; iter < 22; iter++) {
    for (let i = 0; i < pts.length; i++) {
      for (let j = i + 1; j < pts.length; j++) {
        const a = pts[i];
        const b = pts[j];
        let dx = b.cx - a.cx;
        let dy = b.cy - a.cy;
        let dist = Math.hypot(dx, dy);
        const minDist = a.r + b.r + 6.5;
        if (dist < minDist) {
          if (dist < 0.01) {
            const angle = ((i * 7 + j * 13) % 12) * (Math.PI / 6);
            dx = Math.cos(angle);
            dy = Math.sin(angle);
            dist = 1;
          }
          const push = (minDist - dist) * 0.52;
          const nx = dx / dist;
          const ny = dy / dist;
          a.cx = Math.max(bounds.minX + a.r, Math.min(bounds.maxX - a.r, a.cx - nx * push));
          a.cy = Math.max(bounds.minY + a.r, Math.min(bounds.maxY - a.r, a.cy - ny * push));
          b.cx = Math.max(bounds.minX + b.r, Math.min(bounds.maxX - b.r, b.cx + nx * push));
          b.cy = Math.max(bounds.minY + b.r, Math.min(bounds.maxY - b.r, b.cy + ny * push));
        }
      }
    }
  }

  const occupied: Array<{ x: number; y: number; w: number; h: number }> = pts.map((p) => ({
    x: p.cx - p.r - 2.5,
    y: p.cy - p.r - 2.5,
    w: (p.r + 2.5) * 2,
    h: (p.r + 2.5) * 2,
  }));

  const overlaps = (box: { x: number; y: number; w: number; h: number }) =>
    occupied.some(
      (o) =>
        box.x < o.x + o.w + 3 &&
        box.x + box.w + 3 > o.x &&
        box.y < o.y + o.h + 2.5 &&
        box.y + box.h + 2.5 > o.y
    );

  const inBounds = (box: { x: number; y: number; w: number; h: number }) =>
    box.x >= bounds.minX &&
    box.x + box.w <= bounds.maxX &&
    box.y >= bounds.minY - 6 &&
    box.y + box.h <= bounds.maxY + 4;

  const placed: PlacedNode[] = [];
  let labelCount = 0;

  for (const p of pts) {
    let labelBox: LabelBox | null = null;
    if (labelCount < maxLabels) {
      const text = p.item.name.replace(/\s+/g, "");
      const lw = Math.max(42, text.length * 10.6 + 10);
      const lh = 16;
      const gap = 6;
      const candidates: LabelBox[] = [
        {
          x: p.cx - lw / 2,
          y: p.cy - p.r - lh - gap,
          w: lw,
          h: lh,
          textX: p.cx,
          textY: p.cy - p.r - gap - 4.2,
          anchor: "middle",
          edgeX: p.cx,
          edgeY: p.cy - p.r - gap,
        },
        {
          x: p.cx + p.r + gap,
          y: p.cy - lh / 2,
          w: lw,
          h: lh,
          textX: p.cx + p.r + gap + 5,
          textY: p.cy + 3.6,
          anchor: "start",
          edgeX: p.cx + p.r + gap,
          edgeY: p.cy,
        },
        {
          x: p.cx - lw / 2,
          y: p.cy + p.r + gap,
          w: lw,
          h: lh,
          textX: p.cx,
          textY: p.cy + p.r + gap + 11.6,
          anchor: "middle",
          edgeX: p.cx,
          edgeY: p.cy + p.r + gap,
        },
        {
          x: p.cx - p.r - lw - gap,
          y: p.cy - lh / 2,
          w: lw,
          h: lh,
          textX: p.cx - p.r - gap - 5,
          textY: p.cy + 3.6,
          anchor: "end",
          edgeX: p.cx - p.r - gap,
          edgeY: p.cy,
        },
      ];
      for (const c of candidates) {
        if (inBounds(c) && !overlaps(c)) {
          labelBox = c;
          occupied.push({ x: c.x, y: c.y, w: c.w, h: c.h });
          labelCount += 1;
          break;
        }
      }
    }
    placed.push({ ...p, labelBox });
  }
  return placed;
}

function fmtAxisNum(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 100) return v.toFixed(0);
  if (abs >= 10) return v.toFixed(1);
  return v.toFixed(1);
}

/** Precision Optical-Darkroom Strategic Quadrant Bubble Map (选股战略象限图). */
export function ScreenerQuadrantChart({
  items,
  quadrant,
  strategyName,
  opticTheme,
  inPoolSet,
  tall = false,
  onSelectStock,
  onAddBattlePlan,
}: ScreenerQuadrantChartProps) {
  const uid = useId().replace(/:/g, "");
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [hovered, setHovered] = useState<StrategyArenaPickItem | null>(null);
  const [density, setDensity] = useState<"top16" | "all">("top16");
  const [sweetOnly, setSweetOnly] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [exporting, setExporting] = useState(false);

  const svgRef = useRef<SVGSVGElement | null>(null);
  const fullSvgRef = useRef<SVGSVGElement | null>(null);
  const isLight = opticTheme === "daylight";

  const sweetCount = useMemo(() => items.filter((i) => i.quadrant.sweet).length, [items]);

  const visibleItems = useMemo(() => {
    const base = sweetOnly ? items.filter((i) => i.quadrant.sweet) : items;
    return density === "top16" ? base.slice(0, 16) : base.slice(0, 36);
  }, [items, density, sweetOnly]);

  const pal = useMemo(
    () => ({
      bgStart: isLight ? "#fbfdff" : "#0b111c",
      bgEnd: isLight ? "#f1f5fb" : "#060910",
      frameStroke: isLight ? "rgba(15,23,42,0.1)" : "rgba(148,163,184,0.14)",
      pillBg: isLight ? "rgba(255,255,255,0.92)" : "rgba(12,18,30,0.88)",
      pillStroke: isLight ? "rgba(15,23,42,0.12)" : "rgba(148,163,184,0.22)",
      grid: isLight ? "rgba(15,23,42,0.065)" : "rgba(148,163,184,0.09)",
      zeroLine: isLight ? "rgba(15,23,42,0.18)" : "rgba(148,163,184,0.24)",
      axis: isLight ? "#475569" : "#94a3b8",
      ink: isLight ? "#0f172a" : "#f8fafc",
      up: isLight ? "#e11d48" : "#f23645",
      upLight: isLight ? "#fb7185" : "#ff6b78",
      upDeep: isLight ? "#9f1239" : "#a81322",
      down: isLight ? "#059669" : "#089981",
      gold: isLight ? "#d97706" : "#f59e0b",
      goldLight: isLight ? "#fbbf24" : "#fde68a",
      goldDeep: isLight ? "#92400e" : "#b45309",
      optic: isLight ? "#0284c7" : "#38bdf8",
      opticLight: isLight ? "#38bdf8" : "#93e2ff",
      opticDeep: isLight ? "#075985" : "#0369a1",
      sweetStroke: isLight ? "rgba(217,119,6,0.72)" : "rgba(245,158,11,0.75)",
      sweetHatch: isLight ? "rgba(217,119,6,0.07)" : "rgba(245,158,11,0.08)",
      tooltipBg: isLight ? "rgba(15,23,42,0.94)" : "rgba(10,16,28,0.95)",
    }),
    [isLight]
  );

  const buildChart = (isLarge: boolean) => {
    const W = isLarge ? 1040 : 880;
    const H = isLarge ? 520 : tall ? 420 : 340;
    const padL = 58;
    const padR = 30;
    const padT = 30;
    const padB = 42;
    const innerW = W - padL - padR;
    const innerH = H - padT - padB;

    const source = visibleItems.length > 0 ? visibleItems : items.slice(0, 1);
    const xs = [...source.map((i) => i.quadrant.x), quadrant.sweet_x[0], quadrant.sweet_x[1]];
    const ys = [...source.map((i) => i.quadrant.y), quadrant.sweet_y[0], quadrant.sweet_y[1]];
    const rawMinX = Math.min(...xs);
    const rawMaxX = Math.max(...xs);
    const rawMinY = Math.min(...ys);
    const rawMaxY = Math.max(...ys);
    const spanX = Math.max(rawMaxX - rawMinX, 0.8);
    const spanY = Math.max(rawMaxY - rawMinY, 1.5);
    const minX = rawMinX - spanX * 0.1;
    const maxX = rawMaxX + spanX * 0.12;
    const minY = rawMinY - spanY * 0.12;
    const maxY = rawMaxY + spanY * 0.16;

    const mapX = (v: number) => padL + ((v - minX) / Math.max(maxX - minX, 0.01)) * innerW;
    const mapY = (v: number) => padT + innerH - ((v - minY) / Math.max(maxY - minY, 0.01)) * innerH;

    const sx1 = Math.max(padL, Math.min(padL + innerW, mapX(quadrant.sweet_x[0])));
    const sx2 = Math.max(padL, Math.min(padL + innerW, mapX(quadrant.sweet_x[1])));
    const sy1 = Math.max(padT, Math.min(padT + innerH, mapY(quadrant.sweet_y[1])));
    const sy2 = Math.max(padT, Math.min(padT + innerH, mapY(quadrant.sweet_y[0])));

    const maxSize = Math.max(...visibleItems.map((i) => Math.max(i.quadrant.size, 1)), 10);
    const rawNodes = visibleItems.map((item, idx) => {
      const cx = mapX(item.quadrant.x);
      const cy = mapY(item.quadrant.y);
      const baseMin = isLarge ? 8 : 7;
      const baseSpan = isLarge ? 11.5 : 9.5;
      const r = Math.max(
        baseMin,
        Math.min(baseMin + baseSpan, baseMin + Math.sqrt(Math.max(item.quadrant.size, 0.5) / maxSize) * baseSpan)
      );
      return { item, rank: idx + 1, cx, cy, r };
    });

    const nodes = layoutNonOverlappingNodes(
      rawNodes,
      {
        minX: padL + 4,
        maxX: padL + innerW - 4,
        minY: padT + 4,
        maxY: padT + innerH - 4,
      },
      isLarge ? 22 : 14
    );

    const xTicks = Array.from({ length: 5 }, (_, i) => minX + ((maxX - minX) * i) / 4);
    const yTicks = Array.from({ length: 5 }, (_, i) => minY + ((maxY - minY) * i) / 4);
    const zeroX = minX < 0 && maxX > 0 ? mapX(0) : null;
    const zeroY = minY < 0 && maxY > 0 ? mapY(0) : null;

    return {
      W,
      H,
      padL,
      padR,
      padT,
      padB,
      innerW,
      innerH,
      mapX,
      mapY,
      sx: Math.min(sx1, sx2),
      sy: Math.min(sy1, sy2),
      sw: Math.max(22, Math.abs(sx2 - sx1)),
      sh: Math.max(22, Math.abs(sy2 - sy1)),
      nodes,
      xTicks,
      yTicks,
      zeroX,
      zeroY,
    };
  };

  const chart = useMemo(() => buildChart(false), [visibleItems, items, quadrant, tall]);
  const fullChart = useMemo(() => (fullscreen ? buildChart(true) : null), [fullscreen, visibleItems, items, quadrant]);

  const activeItem = hovered ?? visibleItems[0] ?? null;

  const handleExportPng = async () => {
    const svgEl = fullscreen ? fullSvgRef.current : svgRef.current;
    if (!svgEl || exporting) return;
    setExporting(true);
    try {
      const vb = svgEl.viewBox.baseVal;
      const svgW = vb.width || 880;
      const svgH = vb.height || 340;
      const headerH = 54;
      const scale = 2;

      const clone = svgEl.cloneNode(true) as SVGSVGElement;
      clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      clone.setAttribute("width", String(svgW));
      clone.setAttribute("height", String(svgH));
      const str = new XMLSerializer().serializeToString(clone);
      const blob = new Blob([str], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);

      await new Promise<void>((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
          try {
            const canvas = document.createElement("canvas");
            canvas.width = svgW * scale;
            canvas.height = (svgH + headerH) * scale;
            const ctx = canvas.getContext("2d");
            if (!ctx) throw new Error("Canvas unavailable");
            ctx.scale(scale, scale);
            ctx.fillStyle = pal.bgEnd;
            ctx.fillRect(0, 0, svgW, svgH + headerH);
            ctx.fillStyle = pal.ink;
            ctx.font = "bold 16px 'PingFang SC', 'Microsoft YaHei', sans-serif";
            ctx.fillText(`PGC ${strategyName} · 战略象限图`, 18, 25);
            ctx.fillStyle = pal.gold;
            ctx.font = "600 11.5px 'PingFang SC', 'Microsoft YaHei', sans-serif";
            ctx.fillText(`黄金甜区：${quadrant.sweet_label}（共 ${sweetCount} 只命中）`, 18, 44);
            ctx.drawImage(img, 0, headerH, svgW, svgH);
            const a = document.createElement("a");
            a.download = `PGC_${strategyName}_战略象限图.png`;
            a.href = canvas.toDataURL("image/png");
            a.click();
            resolve();
          } catch (e) {
            reject(e);
          } finally {
            URL.revokeObjectURL(url);
          }
        };
        img.onerror = () => {
          URL.revokeObjectURL(url);
          reject(new Error("SVG 导出失败"));
        };
        img.src = url;
      });
      pushToast({ title: `已导出高清战略象限图`, tone: "success" });
    } catch (err) {
      pushToast({ title: "导出失败", description: String(err), tone: "danger" });
    } finally {
      setExporting(false);
    }
  };

  const renderSvg = (c: ReturnType<typeof buildChart>, refObj: React.RefObject<SVGSVGElement | null>, suffix: string) => {
    const activeNode = activeItem ? c.nodes.find((n) => n.item.symbol === activeItem.symbol) ?? null : null;
    const idPrefix = `${uid}-${suffix}`;
    const sweetInView = c.nodes.filter((n) => n.item.quadrant.sweet).length;

    return (
      <svg
        ref={refObj}
        viewBox={`0 0 ${c.W} ${c.H}`}
        className="block h-auto w-full select-none"
        onMouseLeave={() => setHovered(null)}
      >
        <defs>
          {/* Ambient optical background gradient */}
          <radialGradient id={`${idPrefix}-bg`} cx="70%" cy="28%" r="75%">
            <stop offset="0%" stopColor={pal.bgStart} />
            <stop offset="100%" stopColor={pal.bgEnd} />
          </radialGradient>

          {/* Golden Sweet-Zone soft radial aura */}
          <radialGradient id={`${idPrefix}-sweetGlow`} cx="50%" cy="50%" r="65%">
            <stop offset="0%" stopColor={pal.gold} stopOpacity={isLight ? 0.16 : 0.2} />
            <stop offset="100%" stopColor={pal.gold} stopOpacity={isLight ? 0.04 : 0.05} />
          </radialGradient>

          {/* Diagonal subtle optical hatch inside Sweet Zone */}
          <pattern id={`${idPrefix}-hatch`} width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <line x1="0" y1="0" x2="0" y2="8" stroke={pal.sweetHatch} strokeWidth="1.5" />
          </pattern>

          {/* 3D Specular Luminous Orb Gradients */}
          <radialGradient id={`${idPrefix}-orb-S`} cx="35%" cy="30%" r="68%">
            <stop offset="0%" stopColor={pal.upLight} />
            <stop offset="52%" stopColor={pal.up} />
            <stop offset="100%" stopColor={pal.upDeep} />
          </radialGradient>
          <radialGradient id={`${idPrefix}-orb-A`} cx="35%" cy="30%" r="68%">
            <stop offset="0%" stopColor={pal.goldLight} />
            <stop offset="55%" stopColor={pal.gold} />
            <stop offset="100%" stopColor={pal.goldDeep} />
          </radialGradient>
          <radialGradient id={`${idPrefix}-orb-B`} cx="35%" cy="30%" r="68%">
            <stop offset="0%" stopColor={pal.opticLight} />
            <stop offset="55%" stopColor={pal.optic} />
            <stop offset="100%" stopColor={pal.opticDeep} />
          </radialGradient>

          {/* Soft glow filter for top/active orbs */}
          <filter id={`${idPrefix}-glow`} x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="3.2" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* Base Atmospheric Surface */}
        <rect x={0} y={0} width={c.W} height={c.H} fill={`url(#${idPrefix}-bg)`} />

        {/* Subtle Inner Plot Frame */}
        <rect
          x={c.padL}
          y={c.padT}
          width={c.innerW}
          height={c.innerH}
          rx={6}
          fill="none"
          stroke={pal.frameStroke}
          strokeWidth="1"
        />

        {/* Grid lines + Clean Mono Axis Ticks */}
        {c.xTicks.map((t, idx) => {
          const x = c.mapX(t);
          return (
            <g key={`xg-${idx}`}>
              <line
                x1={x}
                y1={c.padT}
                x2={x}
                y2={c.padT + c.innerH}
                stroke={pal.grid}
                strokeWidth="1"
                strokeDasharray={idx === 0 || idx === 4 ? undefined : "2 4"}
              />
              <text
                x={x}
                y={c.H - 22}
                textAnchor="middle"
                fill={pal.axis}
                fontSize="10"
                fontFamily="'JetBrains Mono', monospace"
              >
                {fmtAxisNum(t)}
              </text>
            </g>
          );
        })}
        {c.yTicks.map((t, idx) => {
          const y = c.mapY(t);
          return (
            <g key={`yg-${idx}`}>
              <line
                x1={c.padL}
                y1={y}
                x2={c.padL + c.innerW}
                y2={y}
                stroke={pal.grid}
                strokeWidth="1"
                strokeDasharray={idx === 0 || idx === 4 ? undefined : "2 4"}
              />
              <text
                x={c.padL - 8}
                y={y + 3.5}
                textAnchor="end"
                fill={pal.axis}
                fontSize="10"
                fontFamily="'JetBrains Mono', monospace"
              >
                {fmtAxisNum(t)}
              </text>
            </g>
          );
        })}

        {/* Zero-axis highlight hairlines when 0 lies inside range */}
        {c.zeroX !== null && (
          <line
            x1={c.zeroX}
            y1={c.padT}
            x2={c.zeroX}
            y2={c.padT + c.innerH}
            stroke={pal.zeroLine}
            strokeWidth="1"
            strokeDasharray="4 3"
          />
        )}
        {c.zeroY !== null && (
          <line
            x1={c.padL}
            y1={c.zeroY}
            x2={c.padL + c.innerW}
            y2={c.zeroY}
            stroke={pal.zeroLine}
            strokeWidth="1"
            strokeDasharray="4 3"
          />
        )}

        {/* Precision Optical Golden Sweet-Zone Target Lock */}
        <g>
          <rect
            x={c.sx}
            y={c.sy}
            width={c.sw}
            height={c.sh}
            rx={10}
            fill={`url(#${idPrefix}-sweetGlow)`}
          />
          <rect
            x={c.sx}
            y={c.sy}
            width={c.sw}
            height={c.sh}
            rx={10}
            fill={`url(#${idPrefix}-hatch)`}
            stroke={pal.sweetStroke}
            strokeWidth="1.15"
            strokeDasharray="5 4"
          />

          {/* 4 Aerospace Precision Reticle Corner Brackets */}
          {(() => {
            const k = Math.min(12, c.sw * 0.25, c.sh * 0.25);
            const x1 = c.sx;
            const y1 = c.sy;
            const x2 = c.sx + c.sw;
            const y2 = c.sy + c.sh;
            return (
              <g stroke={pal.gold} strokeWidth="2.2" fill="none" strokeLinecap="round">
                <path d={`M ${x1} ${y1 + k} L ${x1} ${y1 + 2} Q ${x1} ${y1} ${x1 + 2} ${y1} L ${x1 + k} ${y1}`} />
                <path d={`M ${x2 - k} ${y1} L ${x2 - 2} ${y1} Q ${x2} ${y1} ${x2} ${y1 + 2} L ${x2} ${y1 + k}`} />
                <path d={`M ${x1} ${y2 - k} L ${x1} ${y2 - 2} Q ${x1} ${y2} ${x1 + 2} ${y2} L ${x1 + k} ${y2}`} />
                <path d={`M ${x2 - k} ${y2} L ${x2 - 2} ${y2} Q ${x2} ${y2} ${x2} ${y2 - 2} L ${x2} ${y2 - k}`} />
              </g>
            );
          })()}

          {/* Sweet Zone Corner Pill Tag */}
          {(() => {
            const badgeText = `★ ${quadrant.sweet_label} · ${sweetInView}只`;
            const bw = Math.min(c.sw - 12, Math.max(94, badgeText.length * 9.5 + 16));
            const bx = c.sx + 7;
            const by = c.sy + 7;
            return (
              <g pointerEvents="none">
                <rect
                  x={bx}
                  y={by}
                  width={Math.max(76, bw)}
                  height={18}
                  rx={5}
                  fill={isLight ? "rgba(255,251,235,0.92)" : "rgba(15,20,32,0.84)"}
                  stroke={pal.sweetStroke}
                  strokeWidth="0.9"
                />
                <text
                  x={bx + 7}
                  y={by + 12.5}
                  fill={pal.gold}
                  fontSize="10"
                  fontWeight="700"
                >
                  {badgeText}
                </text>
              </g>
            );
          })()}
        </g>

        {/* Active Crosshair Projection Lines + Live Axis Coordinate Pills */}
        {activeNode && (
          <g pointerEvents="none">
            <line
              x1={activeNode.cx}
              y1={c.padT}
              x2={activeNode.cx}
              y2={c.padT + c.innerH}
              stroke={pal.optic}
              strokeOpacity="0.45"
              strokeWidth="1"
              strokeDasharray="3 3"
            />
            <line
              x1={c.padL}
              y1={activeNode.cy}
              x2={c.padL + c.innerW}
              y2={activeNode.cy}
              stroke={pal.optic}
              strokeOpacity="0.45"
              strokeWidth="1"
              strokeDasharray="3 3"
            />
            {/* X-axis coordinate pill */}
            <rect
              x={activeNode.cx - 22}
              y={c.padT + c.innerH + 3}
              width={44}
              height={15}
              rx={4}
              fill={pal.optic}
            />
            <text
              x={activeNode.cx}
              y={c.padT + c.innerH + 13.5}
              textAnchor="middle"
              fill="#06090e"
              fontSize="9.5"
              fontWeight="700"
              fontFamily="'JetBrains Mono', monospace"
            >
              {fmtAxisNum(activeNode.item.quadrant.x)}
            </text>
            {/* Y-axis coordinate pill */}
            <rect
              x={8}
              y={activeNode.cy - 8}
              width={44}
              height={16}
              rx={4}
              fill={pal.optic}
            />
            <text
              x={30}
              y={activeNode.cy + 3.2}
              textAnchor="middle"
              fill="#06090e"
              fontSize="9.5"
              fontWeight="700"
              fontFamily="'JetBrains Mono', monospace"
            >
              {fmtAxisNum(activeNode.item.quadrant.y)}
            </text>
          </g>
        )}

        {/* Axis Captions */}
        <text
          x={c.padL + c.innerW / 2}
          y={c.H - 6}
          textAnchor="middle"
          fill={pal.axis}
          fontSize="11"
          fontWeight="600"
        >
          {quadrant.x_label}
        </text>
        <text
          x={16}
          y={c.padT + c.innerH / 2}
          textAnchor="middle"
          fill={pal.axis}
          fontSize="11"
          fontWeight="600"
          transform={`rotate(-90 16 ${c.padT + c.innerH / 2})`}
        >
          {quadrant.y_label}
        </text>

        {/* Layer 1: Luminous Specular Orbs */}
        {c.nodes.map(({ item, rank, cx, cy, r }) => {
          const isActive = activeItem?.symbol === item.symbol;
          const inPool = inPoolSet.has(item.symbol);
          const gradId =
            item.grade === "S"
              ? `${idPrefix}-orb-S`
              : item.grade === "A"
              ? `${idPrefix}-orb-A`
              : `${idPrefix}-orb-B`;
          const solidCol = item.grade === "S" ? pal.up : item.grade === "A" ? pal.gold : pal.optic;
          const drawR = isActive ? r + 2.5 : r;
          const dimmed = hovered && !isActive;

          return (
            <g
              key={`dot-${item.symbol}`}
              className="cursor-pointer transition-opacity duration-150"
              opacity={dimmed ? 0.34 : 1}
              onMouseEnter={() => setHovered(item)}
              onClick={() => onSelectStock(item.symbol)}
              onContextMenu={(e) => {
                e.preventDefault();
                openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
              }}
            >
              {/* Soft active halo */}
              {isActive && (
                <circle
                  cx={cx}
                  cy={cy}
                  r={drawR + 6.5}
                  fill={solidCol}
                  fillOpacity="0.18"
                  stroke={solidCol}
                  strokeOpacity="0.55"
                  strokeWidth="1"
                />
              )}

              {/* Sweet-zone golden double orbit ring */}
              {item.quadrant.sweet && (
                <circle
                  cx={cx}
                  cy={cy}
                  r={drawR + 3.2}
                  fill="none"
                  stroke={pal.gold}
                  strokeOpacity={isActive ? 0.92 : 0.55}
                  strokeWidth="1.25"
                  strokeDasharray={isActive ? undefined : "3 2"}
                />
              )}

              {/* 3D Specular Gradient Orb */}
              <circle
                cx={cx}
                cy={cy}
                r={drawR}
                fill={`url(#${gradId})`}
                stroke={inPool ? "#ffffff" : isActive ? pal.ink : "rgba(255,255,255,0.28)"}
                strokeWidth={inPool || isActive ? 1.8 : 0.9}
                filter={isActive || item.grade === "S" ? `url(#${idPrefix}-glow)` : undefined}
              />

              {/* Tiny crisp specular glint */}
              <circle
                cx={cx - drawR * 0.32}
                cy={cy - drawR * 0.32}
                r={Math.max(1.4, drawR * 0.18)}
                fill="#ffffff"
                fillOpacity="0.55"
                pointerEvents="none"
              />

              {/* Rank / Grade glyph inside larger orbs */}
              {drawR >= 10.5 && (
                <text
                  x={cx}
                  y={cy + 3.3}
                  textAnchor="middle"
                  fill="#ffffff"
                  fontSize="9"
                  fontWeight="800"
                  fontFamily="'JetBrains Mono', monospace"
                  pointerEvents="none"
                >
                  {rank <= 9 ? rank : item.grade}
                </text>
              )}
            </g>
          );
        })}

        {/* Layer 2: Crisp Leader-Anchored Static Pill Labels */}
        {c.nodes.map(({ item, cx, cy, labelBox }) => {
          if (!labelBox || item.symbol === hovered?.symbol) return null;
          const isActive = activeItem?.symbol === item.symbol;
          const solidCol = item.grade === "S" ? pal.up : item.grade === "A" ? pal.gold : pal.optic;
          return (
            <g
              key={`lbl-${item.symbol}`}
              className="cursor-pointer transition-opacity duration-150"
              opacity={hovered ? 0.35 : 0.96}
              onMouseEnter={() => setHovered(item)}
              onClick={() => onSelectStock(item.symbol)}
              onContextMenu={(e) => {
                e.preventDefault();
                openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
              }}
            >
              <line
                x1={cx}
                y1={cy}
                x2={labelBox.edgeX}
                y2={labelBox.edgeY}
                stroke={isActive ? pal.optic : pal.pillStroke}
                strokeWidth="0.9"
                strokeOpacity="0.65"
              />
              <rect
                x={labelBox.x}
                y={labelBox.y}
                width={labelBox.w}
                height={labelBox.h}
                rx={5}
                fill={pal.pillBg}
                stroke={isActive ? pal.optic : pal.pillStroke}
                strokeWidth={isActive ? 1.1 : 0.75}
              />
              {/* Tiny grade accent dot on left edge of pill */}
              <circle
                cx={labelBox.x + 4.5}
                cy={labelBox.y + labelBox.h / 2}
                r={2}
                fill={solidCol}
              />
              <text
                x={labelBox.anchor === "middle" ? labelBox.textX + 2.5 : labelBox.anchor === "start" ? labelBox.x + 9.5 : labelBox.textX}
                y={labelBox.textY}
                textAnchor={labelBox.anchor}
                fill={isActive ? pal.ink : pal.axis}
                fontSize="9.8"
                fontWeight={isActive ? "700" : "600"}
              >
                {item.name.replace(/\s+/g, "")}
              </text>
            </g>
          );
        })}

        {/* Layer 3: Rich Glass Hover HUD Tooltip */}
        {hovered && activeNode && (() => {
          const nm = hovered.name.replace(/\s+/g, "");
          const pctStr = fmtPct(hovered.pct_chg);
          const line1 = `${hovered.grade}级 ${nm}  ${fmtPrice(hovered.price)} (${pctStr})`;
          const line2 = `${hovered.signal_tag} · 评分 ${hovered.score.toFixed(0)}${hovered.quadrant.sweet ? " · ★甜区" : ""}`;
          const bw = Math.max(168, Math.max(line1.length * 7.6, line2.length * 7.2) + 22);
          const bh = 42;
          const bx = Math.max(c.padL + 6, Math.min(c.padL + c.innerW - bw - 6, activeNode.cx - bw / 2));
          const aboveY = activeNode.cy - activeNode.r - bh - 12;
          const by = aboveY < c.padT + 4 ? Math.min(c.padT + c.innerH - bh - 4, activeNode.cy + activeNode.r + 12) : aboveY;
          const accent = hovered.grade === "S" ? pal.up : hovered.grade === "A" ? pal.gold : pal.optic;

          return (
            <g pointerEvents="none">
              <rect
                x={bx}
                y={by}
                width={bw}
                height={bh}
                rx={8}
                fill={pal.tooltipBg}
                stroke={accent}
                strokeWidth="1.25"
              />
              <rect x={bx} y={by + 7} width={3.2} height={bh - 14} rx={1.6} fill={accent} />
              <text
                x={bx + 11}
                y={by + 16.5}
                fill="#f8fafc"
                fontSize="10.8"
                fontWeight="700"
                fontFamily="'Plus Jakarta Sans', 'PingFang SC', sans-serif"
              >
                {nm}{" "}
                <tspan fill={hovered.pct_chg >= 0 ? "#ff6b78" : "#34d399"} fontFamily="'JetBrains Mono', monospace">
                  {fmtPrice(hovered.price)} {pctStr}
                </tspan>
              </text>
              <text
                x={bx + 11}
                y={by + 32.5}
                fill="#cbd5e1"
                fontSize="9.8"
                fontWeight="600"
              >
                {line2}
              </text>
            </g>
          );
        })()}
      </svg>
    );
  };

  if (items.length === 0) {
    return (
      <div className="flex h-56 items-center justify-center rounded-xl border border-dashed border-hairline bg-panel text-xs text-ink2">
        当前策略在今日行情下暂无命中标的，可切换其他策略或进入「战绩验真与 AI 进化」查看历史回测。
      </div>
    );
  }

  return (
    <div className="panel-card flex flex-col overflow-hidden">
      {/* Premium Header, Sweet Filter, Legend & Actions */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-subtle/40 px-3 py-2 text-[11px]">
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-1.5 font-bold text-ink1">
            <Sparkles className="h-3.5 w-3.5 text-gold" />
            {strategyName} · 战略象限图
          </span>
          <button
            type="button"
            onClick={() => setSweetOnly((v) => !v)}
            title="点击仅看落在黄金甜区的高胜率标的"
            className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[10px] font-semibold transition-colors ${
              sweetOnly
                ? "border-gold bg-gold text-slate-950"
                : "border-gold/50 bg-gold/12 text-gold hover:bg-gold/20"
            }`}
          >
            <Filter className="h-2.5 w-2.5" />
            {sweetOnly ? `已筛选黄金甜区 (${sweetCount})` : `黄金甜区：${quadrant.sweet_label} (${sweetCount}只)`}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[10px] text-ink2">
          <span className="hidden items-center gap-1 sm:inline-flex">
            <span className="h-2.5 w-2.5 rounded-full bg-gradient-to-br from-rose-400 to-up shadow-sm" />
            S级
          </span>
          <span className="hidden items-center gap-1 sm:inline-flex">
            <span className="h-2.5 w-2.5 rounded-full bg-gradient-to-br from-amber-200 to-gold shadow-sm" />
            A级
          </span>
          <span className="hidden items-center gap-1 sm:inline-flex">
            <span className="h-2.5 w-2.5 rounded-full bg-gradient-to-br from-sky-200 to-optic shadow-sm" />
            B级
          </span>

          {items.length > 16 && !sweetOnly && (
            <div className="flex items-center gap-0.5 rounded-md border border-hairline bg-panel p-0.5 text-[10px]">
              <button
                type="button"
                onClick={() => setDensity("top16")}
                className={`rounded px-1.5 py-0.5 font-medium ${
                  density === "top16" ? "bg-optic font-bold text-slate-950" : "text-ink2 hover:text-ink1"
                }`}
              >
                前16
              </button>
              <button
                type="button"
                onClick={() => setDensity("all")}
                className={`rounded px-1.5 py-0.5 font-medium ${
                  density === "all" ? "bg-optic font-bold text-slate-950" : "text-ink2 hover:text-ink1"
                }`}
              >
                全部({Math.min(items.length, 36)})
              </button>
            </div>
          )}

          <button
            type="button"
            onClick={() => setFullscreen(true)}
            title="全屏放大精赏象限图"
            className="flex items-center gap-0.5 rounded-md border border-hairline bg-panel px-1.5 py-0.5 text-ink2 transition-colors hover:border-optic/60 hover:text-ink1"
          >
            <Maximize2 className="h-3 w-3" />
            <span className="hidden md:inline">全屏</span>
          </button>

          <button
            type="button"
            disabled={exporting}
            onClick={handleExportPng}
            title="导出 2 倍高清 PNG 象限图"
            className="flex items-center gap-0.5 rounded-md border border-hairline bg-panel px-1.5 py-0.5 text-ink2 transition-colors hover:border-gold/60 hover:text-gold disabled:opacity-40"
          >
            <Download className="h-3 w-3" />
            <span className="hidden md:inline">高清图</span>
          </button>
        </div>
      </div>

      {/* Main Optical Quadrant SVG */}
      <div className="relative w-full">
        {visibleItems.length === 0 ? (
          <div className="flex h-48 flex-col items-center justify-center gap-2 text-xs text-ink2">
            <span>今日暂无标的严格落入甜区，可取消筛选查看全部候选。</span>
            <button
              type="button"
              onClick={() => setSweetOnly(false)}
              className="rounded-md bg-optic/15 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic/25"
            >
              显示全部候选
            </button>
          </div>
        ) : (
          renderSvg(chart, svgRef, "main")
        )}
      </div>

      {/* Bottom Interactive Inspector Strip */}
      {activeItem && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline bg-rail px-3 py-2 text-[11px]">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span
                className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${
                  activeItem.grade === "S"
                    ? "border-up/45 bg-up/15 text-up"
                    : activeItem.grade === "A"
                    ? "border-gold/45 bg-gold/15 text-gold"
                    : "border-optic/45 bg-optic/15 text-optic"
                }`}
              >
                {activeItem.grade}级 · {activeItem.score.toFixed(0)}分
              </span>
              {activeItem.quadrant.sweet && (
                <span className="rounded border border-gold/45 bg-gold/12 px-1.5 py-0.5 text-[10px] font-bold text-gold">
                  ★ 甜区命中
                </span>
              )}
              <button
                type="button"
                onClick={() => onSelectStock(activeItem.symbol)}
                className="font-bold text-ink1 hover:text-optic"
              >
                {activeItem.name}
              </button>
              <span className="font-mono-num text-[10px] text-ink2">{activeItem.code}</span>
              <span className="font-mono-num font-bold text-ink1">{fmtPrice(activeItem.price)}</span>
              <span className={`font-mono-num font-bold ${activeItem.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                {fmtPct(activeItem.pct_chg)}
              </span>
              <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-gold">{activeItem.signal_tag}</span>
            </div>
            <p className="mt-0.5 truncate text-[10.5px] text-ink2">{activeItem.reason_brief}</p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              onClick={() => onSelectStock(activeItem.symbol)}
              className="rounded-md border border-hairline bg-panel px-2.5 py-1 text-[10.5px] font-medium text-ink1 hover:border-optic"
            >
              看K线
            </button>
            <button
              type="button"
              onClick={() => onAddBattlePlan(activeItem.symbol)}
              className="flex items-center gap-0.5 rounded-md bg-optic px-2.5 py-1 text-[10.5px] font-bold text-slate-950 hover:opacity-90"
            >
              <Plus className="h-3 w-3" />
              {inPoolSet.has(activeItem.symbol) ? "已在作战池" : "加入明日作战"}
            </button>
          </div>
        </div>
      )}

      {/* Fullscreen High-Resolution Quadrant Dialog */}
      <Dialog.Root open={fullscreen} onOpenChange={setFullscreen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm" />
          <Dialog.Content
            aria-describedby={undefined}
            className="glass-surface pgc-pop-in fixed inset-4 z-50 mx-auto flex max-w-[1320px] flex-col overflow-hidden rounded-2xl border border-line-strong shadow-2xl outline-none"
          >
            <div className="flex items-center justify-between border-b border-hairline bg-panel px-4 py-2.5">
              <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
                <Sparkles className="h-4 w-4 text-gold" />
                {strategyName} · 全屏战略象限图
                <span className="rounded border border-gold/45 bg-gold/12 px-2 py-0.5 text-[11px] font-semibold text-gold">
                  黄金甜区：{quadrant.sweet_label}
                </span>
              </Dialog.Title>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={exporting}
                  onClick={handleExportPng}
                  className="flex items-center gap-1 rounded-md bg-gold px-2.5 py-1 text-xs font-bold text-slate-950 hover:opacity-90"
                >
                  <Download className="h-3.5 w-3.5" />
                  导出高清图
                </button>
                <Dialog.Close className="rounded-md border border-hairline p-1 text-ink2 hover:bg-subtle hover:text-ink1">
                  <X className="h-4 w-4" />
                </Dialog.Close>
              </div>
            </div>
            <div className="min-h-0 flex-1 overflow-auto p-4">
              {fullChart && (
                <div className="overflow-hidden rounded-xl border border-hairline">
                  {renderSvg(fullChart, fullSvgRef, "full")}
                </div>
              )}
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
