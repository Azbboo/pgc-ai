"use client";

import { useId, useMemo, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Compass, Download, Maximize2, X } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { OpticTheme, ThemeRadarItem } from "@/types/terminal";

interface ThemeQuadrantChartProps {
  themes: ThemeRadarItem[];
  selectedSym: string;
  opticTheme: OpticTheme;
  onSelectTheme: (themeSymbol: string) => void;
}

interface LabelBox {
  x: number;
  y: number;
  w: number;
  h: number;
  tx: number;
  ty: number;
  anchor: "middle" | "start" | "end";
  edgeX: number;
  edgeY: number;
}

function fmtTick(v: number, unit: string): string {
  const s = Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1);
  return `${v > 0 ? "+" : ""}${s}${unit}`;
}

/**
 * Luminous Optical Star Map for Theme Wind-Mouths (题材异动 · 主线象限星图):
 * - 4 Atmospheric Tinted Quadrants with live theme-count badges
 * - 3D Specular Theme Orbs sized by Limit-Up Count (with zt_count badge inside large stars)
 * - Live X/Y Crosshair Axis Coordinate Readouts + Floating Glass Hover Star Card
 * - Fullscreen Interactive Star Map Dialog + 2x Retina PNG Export
 */
export function ThemeQuadrantChart({
  themes,
  selectedSym,
  opticTheme,
  onSelectTheme,
}: ThemeQuadrantChartProps) {
  const uid = useId().replace(/:/g, "");
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [yMetric, setYMetric] = useState<"net" | "pct">("net");
  const [hovered, setHovered] = useState<ThemeRadarItem | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [exporting, setExporting] = useState(false);

  const svgRef = useRef<SVGSVGElement | null>(null);
  const fullSvgRef = useRef<SVGSVGElement | null>(null);
  const isLight = opticTheme === "daylight";

  const pal = useMemo(
    () => ({
      bgStart: isLight ? "#fbfdff" : "#0b111d",
      bgEnd: isLight ? "#f0f4fa" : "#060910",
      frameStroke: isLight ? "rgba(15,23,42,0.1)" : "rgba(148,163,184,0.14)",
      pillBg: isLight ? "rgba(255,255,255,0.92)" : "rgba(12,18,30,0.88)",
      pillStroke: isLight ? "rgba(15,23,42,0.12)" : "rgba(148,163,184,0.22)",
      grid: isLight ? "rgba(15,23,42,0.06)" : "rgba(148,163,184,0.085)",
      cross: isLight ? "rgba(15,23,42,0.24)" : "rgba(148,163,184,0.3)",
      axis: isLight ? "#475569" : "#94a3b8",
      ink: isLight ? "#0f172a" : "#f8fafc",
      up: isLight ? "#e11d48" : "#f23645",
      upLight: isLight ? "#fb7185" : "#ff6b78",
      upDeep: isLight ? "#9f1239" : "#a81322",
      down: isLight ? "#059669" : "#089981",
      downLight: isLight ? "#34d399" : "#2dd4bf",
      downDeep: isLight ? "#065f46" : "#065f46",
      gold: isLight ? "#d97706" : "#f59e0b",
      goldLight: isLight ? "#fbbf24" : "#fde68a",
      goldDeep: isLight ? "#92400e" : "#b45309",
      optic: isLight ? "#0284c7" : "#38bdf8",
      opticLight: isLight ? "#38bdf8" : "#93e2ff",
      opticDeep: isLight ? "#075985" : "#0369a1",
      tooltipBg: isLight ? "rgba(15,23,42,0.94)" : "rgba(10,16,28,0.95)",
    }),
    [isLight]
  );

  const sample = useMemo(() => themes.slice(0, 24), [themes]);

  const buildLayout = (isLarge: boolean) => {
    const W = isLarge ? 1040 : 840;
    const H = isLarge ? 500 : 228;
    const padL = 54;
    const padR = 24;
    const padT = 22;
    const padB = 34;
    const innerW = W - padL - padR;
    const innerH = H - padT - padB;

    const getX = (t: ThemeRadarItem) => t.cum_5d_pct ?? t.pct_chg * 1.5;
    const getY = (t: ThemeRadarItem) => (yMetric === "net" ? t.main_net_yi : t.pct_chg);

    const xs = [...sample.map(getX), 3.0, 0.0];
    const ys = [...sample.map(getY), 0.0];
    const rawMinX = Math.min(...xs);
    const rawMaxX = Math.max(...xs);
    const rawMinY = Math.min(...ys);
    const rawMaxY = Math.max(...ys);
    const spanX = Math.max(rawMaxX - rawMinX, 4.0);
    const spanY = Math.max(rawMaxY - rawMinY, 2.0);
    const minX = rawMinX - spanX * 0.1;
    const maxX = rawMaxX + spanX * 0.14;
    const minY = rawMinY - spanY * 0.14;
    const maxY = rawMaxY + spanY * 0.18;

    const mapX = (v: number) => padL + ((v - minX) / Math.max(maxX - minX, 0.01)) * innerW;
    const mapY = (v: number) => padT + innerH - ((v - minY) / Math.max(maxY - minY, 0.01)) * innerH;

    const midX = Math.max(padL + 40, Math.min(padL + innerW - 40, mapX(3.0)));
    const midY = Math.max(padT + 28, Math.min(padT + innerH - 28, mapY(0.0)));

    const maxZt = Math.max(...sample.map((t) => Math.max(t.zt_count, 1)), 4);
    const pts = sample.map((t, idx) => {
      const xv = getX(t);
      const yv = getY(t);
      const cx = mapX(xv);
      const cy = mapY(yv);
      const minR = isLarge ? 7.5 : 6.2;
      const spanR = isLarge ? 12 : 8.8;
      const r = Math.max(minR, Math.min(minR + spanR, minR + Math.sqrt(Math.max(t.zt_count, 0.4) / maxZt) * spanR));
      const quadKey: "mainline" | "start" | "diverge" | "weak" =
        xv >= 3 && yv >= 0
          ? "mainline"
          : xv < 3 && yv >= 0
          ? "start"
          : xv >= 3 && yv < 0
          ? "diverge"
          : "weak";
      const tag =
        t.quadrant_tag ||
        (quadKey === "mainline"
          ? "持续真主线"
          : quadKey === "start"
          ? "新启动试错"
          : quadKey === "diverge"
          ? "高位分歧"
          : "一日游/弱反抽");
      return { t, idx, xv, yv, cx, cy, r, quadKey, tag };
    });

    // Gentle deterministic repulsion to prevent stacked stars
    for (let iter = 0; iter < 18; iter++) {
      for (let i = 0; i < pts.length; i++) {
        for (let j = i + 1; j < pts.length; j++) {
          const a = pts[i];
          const b = pts[j];
          let dx = b.cx - a.cx;
          let dy = b.cy - a.cy;
          let dist = Math.hypot(dx, dy);
          const minDist = a.r + b.r + 5.5;
          if (dist < minDist) {
            if (dist < 0.01) {
              const angle = ((i * 5 + j * 11) % 12) * (Math.PI / 6);
              dx = Math.cos(angle);
              dy = Math.sin(angle);
              dist = 1;
            }
            const push = (minDist - dist) * 0.5;
            a.cx = Math.max(padL + a.r, Math.min(padL + innerW - a.r, a.cx - (dx / dist) * push));
            a.cy = Math.max(padT + a.r, Math.min(padT + innerH - a.r, a.cy - (dy / dist) * push));
            b.cx = Math.max(padL + b.r, Math.min(padL + innerW - b.r, b.cx + (dx / dist) * push));
            b.cy = Math.max(padT + b.r, Math.min(padT + innerH - b.r, b.cy + (dy / dist) * push));
          }
        }
      }
    }

    const qCounts = {
      mainline: pts.filter((p) => p.quadKey === "mainline").length,
      start: pts.filter((p) => p.quadKey === "start").length,
      diverge: pts.filter((p) => p.quadKey === "diverge").length,
      weak: pts.filter((p) => p.quadKey === "weak").length,
    };

    const occupied = pts.map((p) => ({
      x: p.cx - p.r - 2,
      y: p.cy - p.r - 2,
      w: (p.r + 2) * 2,
      h: (p.r + 2) * 2,
    }));
    const overlaps = (box: { x: number; y: number; w: number; h: number }) =>
      occupied.some(
        (o) => box.x < o.x + o.w + 2.5 && box.x + box.w + 2.5 > o.x && box.y < o.y + o.h + 2 && box.y + box.h + 2 > o.y
      );

    let labeled = 0;
    const maxLabels = isLarge ? 18 : 11;
    const nodes = pts.map((p) => {
      const shortLbl = p.t.theme_name.length > 6 ? `${p.t.theme_name.slice(0, 6)}…` : p.t.theme_name;
      const lw = Math.max(40, shortLbl.length * 9.8 + 12);
      const lh = 15;
      const gap = 5;
      let labelBox: LabelBox | null = null;
      if (labeled < maxLabels || p.t.theme_symbol === selectedSym) {
        const cands: LabelBox[] = [
          {
            x: p.cx - lw / 2,
            y: p.cy - p.r - lh - gap,
            w: lw,
            h: lh,
            tx: p.cx,
            ty: p.cy - p.r - gap - 4,
            anchor: "middle",
            edgeX: p.cx,
            edgeY: p.cy - p.r - gap,
          },
          {
            x: p.cx + p.r + gap,
            y: p.cy - lh / 2,
            w: lw,
            h: lh,
            tx: p.cx + p.r + gap + 5,
            ty: p.cy + 3.4,
            anchor: "start",
            edgeX: p.cx + p.r + gap,
            edgeY: p.cy,
          },
          {
            x: p.cx - lw / 2,
            y: p.cy + p.r + gap,
            w: lw,
            h: lh,
            tx: p.cx,
            ty: p.cy + p.r + gap + 11,
            anchor: "middle",
            edgeX: p.cx,
            edgeY: p.cy + p.r + gap,
          },
          {
            x: p.cx - p.r - lw - gap,
            y: p.cy - lh / 2,
            w: lw,
            h: lh,
            tx: p.cx - p.r - gap - 5,
            ty: p.cy + 3.4,
            anchor: "end",
            edgeX: p.cx - p.r - gap,
            edgeY: p.cy,
          },
        ];
        for (const c of cands) {
          if (
            c.x >= padL + 2 &&
            c.x + c.w <= padL + innerW - 2 &&
            c.y >= padT + 18 &&
            c.y + c.h <= padT + innerH - 16 &&
            !overlaps(c)
          ) {
            labelBox = c;
            occupied.push({ x: c.x, y: c.y, w: c.w, h: c.h });
            labeled += 1;
            break;
          }
        }
      }
      return { ...p, shortLbl, labelBox };
    });

    const xTicks = Array.from({ length: 5 }, (_, i) => minX + ((maxX - minX) * i) / 4);
    const yTicks = Array.from({ length: 4 }, (_, i) => minY + ((maxY - minY) * i) / 3);

    return { W, H, padL, padR, padT, padB, innerW, innerH, midX, midY, mapX, mapY, xTicks, yTicks, qCounts, nodes };
  };

  const layout = useMemo(() => buildLayout(false), [sample, yMetric, selectedSym]);
  const fullLayout = useMemo(() => (fullscreen ? buildLayout(true) : null), [fullscreen, sample, yMetric, selectedSym]);

  const active = hovered ?? sample.find((t) => t.theme_symbol === selectedSym) ?? sample[0] ?? null;

  const handleExportPng = async () => {
    const svgEl = fullscreen ? fullSvgRef.current : svgRef.current;
    if (!svgEl || exporting) return;
    setExporting(true);
    try {
      const vb = svgEl.viewBox.baseVal;
      const svgW = vb.width || 840;
      const svgH = vb.height || 228;
      const headerH = 48;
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
            ctx.font = "bold 15px 'PingFang SC', 'Microsoft YaHei', sans-serif";
            ctx.fillText("PGC 全市场主线象限星图", 16, 23);
            ctx.fillStyle = pal.gold;
            ctx.font = "600 11px 'PingFang SC', 'Microsoft YaHei', sans-serif";
            ctx.fillText(
              `横轴：近5日持续度 ｜ 纵轴：${yMetric === "net" ? "今日主力净额(亿)" : "今日涨幅(%)"} ｜ 气泡大小：涨停家数`,
              16,
              40
            );
            ctx.drawImage(img, 0, headerH, svgW, svgH);
            const a = document.createElement("a");
            a.download = "PGC_主线象限星图.png";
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
          reject(new Error("星图导出失败"));
        };
        img.src = url;
      });
      pushToast({ title: "已导出高清主线象限星图", tone: "success" });
    } catch (err) {
      pushToast({ title: "导出失败", description: String(err), tone: "danger" });
    } finally {
      setExporting(false);
    }
  };

  const renderSvg = (
    c: ReturnType<typeof buildLayout>,
    refObj: React.RefObject<SVGSVGElement | null>,
    suffix: string
  ) => {
    const idPrefix = `${uid}-${suffix}`;
    const focusedNode = active ? c.nodes.find((n) => n.t.theme_symbol === active.theme_symbol) ?? null : null;
    const hoveredNode = hovered ? c.nodes.find((n) => n.t.theme_symbol === hovered.theme_symbol) ?? null : null;

    const rightW = Math.max(0, c.padL + c.innerW - c.midX);
    const leftW = Math.max(0, c.midX - c.padL);
    const topH = Math.max(0, c.midY - c.padT);
    const botH = Math.max(0, c.padT + c.innerH - c.midY);

    return (
      <svg
        ref={refObj}
        viewBox={`0 0 ${c.W} ${c.H}`}
        className="h-full w-full select-none rounded-lg border border-hairline"
        onMouseLeave={() => setHovered(null)}
      >
        <defs>
          <radialGradient id={`${idPrefix}-bg`} cx="75%" cy="22%" r="80%">
            <stop offset="0%" stopColor={pal.bgStart} />
            <stop offset="100%" stopColor={pal.bgEnd} />
          </radialGradient>

          {/* 4-Quadrant Subtle Atmospheric Tint Washes */}
          <radialGradient id={`${idPrefix}-q-main`} cx="85%" cy="15%" r="90%">
            <stop offset="0%" stopColor={pal.up} stopOpacity={isLight ? 0.12 : 0.16} />
            <stop offset="100%" stopColor={pal.up} stopOpacity="0" />
          </radialGradient>
          <radialGradient id={`${idPrefix}-q-start`} cx="15%" cy="15%" r="90%">
            <stop offset="0%" stopColor={pal.optic} stopOpacity={isLight ? 0.1 : 0.12} />
            <stop offset="100%" stopColor={pal.optic} stopOpacity="0" />
          </radialGradient>
          <radialGradient id={`${idPrefix}-q-div`} cx="85%" cy="85%" r="90%">
            <stop offset="0%" stopColor={pal.gold} stopOpacity={isLight ? 0.08 : 0.1} />
            <stop offset="100%" stopColor={pal.gold} stopOpacity="0" />
          </radialGradient>
          <radialGradient id={`${idPrefix}-q-weak`} cx="15%" cy="85%" r="90%">
            <stop offset="0%" stopColor={pal.down} stopOpacity={isLight ? 0.08 : 0.1} />
            <stop offset="100%" stopColor={pal.down} stopOpacity="0" />
          </radialGradient>

          {/* Specular Star Orbs */}
          <radialGradient id={`${idPrefix}-star-mainline`} cx="35%" cy="30%" r="68%">
            <stop offset="0%" stopColor={pal.upLight} />
            <stop offset="55%" stopColor={pal.up} />
            <stop offset="100%" stopColor={pal.upDeep} />
          </radialGradient>
          <radialGradient id={`${idPrefix}-star-start`} cx="35%" cy="30%" r="68%">
            <stop offset="0%" stopColor={pal.opticLight} />
            <stop offset="55%" stopColor={pal.optic} />
            <stop offset="100%" stopColor={pal.opticDeep} />
          </radialGradient>
          <radialGradient id={`${idPrefix}-star-diverge`} cx="35%" cy="30%" r="68%">
            <stop offset="0%" stopColor={pal.goldLight} />
            <stop offset="55%" stopColor={pal.gold} />
            <stop offset="100%" stopColor={pal.goldDeep} />
          </radialGradient>
          <radialGradient id={`${idPrefix}-star-weak`} cx="35%" cy="30%" r="68%">
            <stop offset="0%" stopColor={pal.downLight} />
            <stop offset="55%" stopColor={pal.down} />
            <stop offset="100%" stopColor={pal.downDeep} />
          </radialGradient>

          <filter id={`${idPrefix}-glow`} x="-55%" y="-55%" width="210%" height="210%">
            <feGaussianBlur stdDeviation="2.8" result="b" />
            <feMerge>
              <feMergeNode in="b" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* Base Canvas */}
        <rect x={0} y={0} width={c.W} height={c.H} fill={`url(#${idPrefix}-bg)`} />

        {/* 4-Quadrant Atmospheric Glow Regions */}
        <rect x={c.midX} y={c.padT} width={rightW} height={topH} fill={`url(#${idPrefix}-q-main)`} />
        <rect x={c.padL} y={c.padT} width={leftW} height={topH} fill={`url(#${idPrefix}-q-start)`} />
        <rect x={c.midX} y={c.midY} width={rightW} height={botH} fill={`url(#${idPrefix}-q-div)`} />
        <rect x={c.padL} y={c.midY} width={leftW} height={botH} fill={`url(#${idPrefix}-q-weak)`} />

        {/* Inner Plot Border */}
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

        {/* Fine Coordinate Grid + Numeric Axis Ticks */}
        {c.xTicks.map((tv, idx) => {
          const x = c.mapX(tv);
          return (
            <g key={`tx-${idx}`}>
              <line
                x1={x}
                y1={c.padT}
                x2={x}
                y2={c.padT + c.innerH}
                stroke={pal.grid}
                strokeDasharray="2 4"
              />
              <text
                x={x}
                y={c.padT + c.innerH + 12}
                textAnchor="middle"
                fill={pal.axis}
                fontSize="9"
                fontFamily="'JetBrains Mono', monospace"
              >
                {fmtTick(tv, "%")}
              </text>
            </g>
          );
        })}
        {c.yTicks.map((tv, idx) => {
          const y = c.mapY(tv);
          return (
            <g key={`ty-${idx}`}>
              <line
                x1={c.padL}
                y1={y}
                x2={c.padL + c.innerW}
                y2={y}
                stroke={pal.grid}
                strokeDasharray="2 4"
              />
              <text
                x={c.padL - 6}
                y={y + 3}
                textAnchor="end"
                fill={pal.axis}
                fontSize="9"
                fontFamily="'JetBrains Mono', monospace"
              >
                {fmtTick(tv, yMetric === "net" ? "亿" : "%")}
              </text>
            </g>
          );
        })}

        {/* Primary Quadrant Crosshair Dividers (X=+3% threshold & Y=0) */}
        <line
          x1={c.midX}
          y1={c.padT}
          x2={c.midX}
          y2={c.padT + c.innerH}
          stroke={pal.cross}
          strokeWidth="1.15"
          strokeDasharray="5 3"
        />
        <line
          x1={c.padL}
          y1={c.midY}
          x2={c.padL + c.innerW}
          y2={c.midY}
          stroke={pal.cross}
          strokeWidth="1.15"
          strokeDasharray="5 3"
        />

        {/* Upper-Right Mainline Target Corner Reticle */}
        <g stroke={pal.up} strokeWidth="1.8" strokeOpacity="0.6" fill="none" strokeLinecap="round">
          <path d={`M ${c.padL + c.innerW - 14} ${c.padT + 1} L ${c.padL + c.innerW - 1} ${c.padT + 1} L ${c.padL + c.innerW - 1} ${c.padT + 14}`} />
        </g>

        {/* 4 Quadrant Pill Corner Badges with Live Theme Count */}
        <g pointerEvents="none">
          {/* Top-Right: 持续真主线 */}
          <rect
            x={c.padL + c.innerW - 96}
            y={c.padT + 5}
            width={90}
            height={17}
            rx={4.5}
            fill={isLight ? "rgba(255,241,242,0.9)" : "rgba(242,54,69,0.16)"}
            stroke={pal.up}
            strokeOpacity="0.45"
            strokeWidth="0.8"
          />
          <text
            x={c.padL + c.innerW - 51}
            y={c.padT + 16.5}
            textAnchor="middle"
            fill={pal.up}
            fontSize="9.5"
            fontWeight="700"
          >
            ★ 持续真主线 {c.qCounts.mainline}
          </text>

          {/* Top-Left: 新启动试错 */}
          <rect
            x={c.padL + 6}
            y={c.padT + 5}
            width={88}
            height={17}
            rx={4.5}
            fill={isLight ? "rgba(240,249,255,0.9)" : "rgba(56,189,248,0.14)"}
            stroke={pal.optic}
            strokeOpacity="0.4"
            strokeWidth="0.8"
          />
          <text
            x={c.padL + 50}
            y={c.padT + 16.5}
            textAnchor="middle"
            fill={pal.optic}
            fontSize="9.5"
            fontWeight="700"
          >
            ⚡ 新启动试错 {c.qCounts.start}
          </text>

          {/* Bottom-Right: 高位分歧兑现 */}
          <rect
            x={c.padL + c.innerW - 96}
            y={c.padT + c.innerH - 22}
            width={90}
            height={16}
            rx={4}
            fill={isLight ? "rgba(255,251,235,0.88)" : "rgba(245,158,11,0.12)"}
            stroke={pal.gold}
            strokeOpacity="0.35"
            strokeWidth="0.7"
          />
          <text
            x={c.padL + c.innerW - 51}
            y={c.padT + c.innerH - 11}
            textAnchor="middle"
            fill={pal.gold}
            fontSize="9"
            fontWeight="600"
          >
            高位分歧 {c.qCounts.diverge}
          </text>

          {/* Bottom-Left: 一日游/弱反抽 */}
          <rect
            x={c.padL + 6}
            y={c.padT + c.innerH - 22}
            width={92}
            height={16}
            rx={4}
            fill={isLight ? "rgba(236,253,245,0.88)" : "rgba(8,153,129,0.12)"}
            stroke={pal.down}
            strokeOpacity="0.35"
            strokeWidth="0.7"
          />
          <text
            x={c.padL + 52}
            y={c.padT + c.innerH - 11}
            textAnchor="middle"
            fill={pal.down}
            fontSize="9"
            fontWeight="600"
          >
            一日游/反抽 {c.qCounts.weak}
          </text>
        </g>

        {/* Crosshair Projection for Focused / Hovered Star */}
        {focusedNode && (
          <g pointerEvents="none">
            <line
              x1={focusedNode.cx}
              y1={c.padT}
              x2={focusedNode.cx}
              y2={c.padT + c.innerH}
              stroke={pal.gold}
              strokeOpacity="0.4"
              strokeDasharray="3 3"
            />
            <line
              x1={c.padL}
              y1={focusedNode.cy}
              x2={c.padL + c.innerW}
              y2={focusedNode.cy}
              stroke={pal.gold}
              strokeOpacity="0.4"
              strokeDasharray="3 3"
            />
          </g>
        )}

        {/* Axis Captions */}
        <text
          x={c.padL + c.innerW / 2}
          y={c.H - 4}
          textAnchor="middle"
          fill={pal.axis}
          fontSize="9.5"
          fontWeight="600"
        >
          近5日主线持续度（累计涨幅% · 虚线阈值 +3%）➔
        </text>
        <text
          x={13}
          y={c.padT + c.innerH / 2}
          textAnchor="middle"
          fill={pal.axis}
          fontSize="9.5"
          fontWeight="600"
          transform={`rotate(-90 13 ${c.padT + c.innerH / 2})`}
        >
          {yMetric === "net" ? "今日主力净额(亿)" : "今日涨幅(%)"}
        </text>

        {/* Layer 1: Specular Star Orbs */}
        {c.nodes.map(({ t, cx, cy, r, quadKey }) => {
          const isSel = t.theme_symbol === selectedSym;
          const isHov = hovered?.theme_symbol === t.theme_symbol;
          const activeStar = isSel || isHov;
          const drawR = activeStar ? r + 2 : r;
          const gradId = `${idPrefix}-star-${quadKey}`;
          const solidCol =
            quadKey === "mainline"
              ? pal.up
              : quadKey === "start"
              ? pal.optic
              : quadKey === "diverge"
              ? pal.gold
              : pal.down;
          const dimmed = hovered && !isHov && !isSel;

          return (
            <g
              key={t.theme_symbol}
              className="cursor-pointer transition-opacity duration-150"
              opacity={dimmed ? 0.3 : 1}
              onMouseEnter={() => setHovered(t)}
              onClick={() => onSelectTheme(t.theme_symbol)}
            >
              {/* Luminous outer aura for selected or strong limit-up theme */}
              {(activeStar || t.zt_count >= 3) && (
                <circle
                  cx={cx}
                  cy={cy}
                  r={drawR + (activeStar ? 5.5 : 3.5)}
                  fill={solidCol}
                  fillOpacity={activeStar ? 0.2 : 0.11}
                  stroke={isSel ? pal.gold : solidCol}
                  strokeOpacity={isSel ? 0.9 : 0.45}
                  strokeWidth={isSel ? 1.5 : 0.9}
                  strokeDasharray={isSel ? "3 2" : undefined}
                />
              )}

              {/* 3D Specular Gradient Star */}
              <circle
                cx={cx}
                cy={cy}
                r={drawR}
                fill={`url(#${gradId})`}
                stroke={isSel ? "#ffffff" : activeStar ? pal.ink : "rgba(255,255,255,0.28)"}
                strokeWidth={isSel ? 1.8 : 0.85}
                filter={activeStar || t.zt_count >= 3 ? `url(#${idPrefix}-glow)` : undefined}
              />

              {/* Specular Glint */}
              <circle
                cx={cx - drawR * 0.32}
                cy={cy - drawR * 0.32}
                r={Math.max(1.2, drawR * 0.18)}
                fill="#ffffff"
                fillOpacity="0.58"
                pointerEvents="none"
              />

              {/* Limit-up count inside larger theme stars */}
              {drawR >= 9.5 && t.zt_count > 0 && (
                <text
                  x={cx}
                  y={cy + 3.1}
                  textAnchor="middle"
                  fill="#ffffff"
                  fontSize="8.8"
                  fontWeight="800"
                  fontFamily="'JetBrains Mono', monospace"
                  pointerEvents="none"
                >
                  {t.zt_count}
                </text>
              )}
            </g>
          );
        })}

        {/* Layer 2: Crisp Leader-Anchored Static Labels */}
        {c.nodes.map(({ t, cx, cy, shortLbl, labelBox, quadKey }) => {
          if (!labelBox || t.theme_symbol === hovered?.theme_symbol) return null;
          const isSel = t.theme_symbol === selectedSym;
          const dotCol =
            quadKey === "mainline"
              ? pal.up
              : quadKey === "start"
              ? pal.optic
              : quadKey === "diverge"
              ? pal.gold
              : pal.down;

          return (
            <g
              key={`tl-${t.theme_symbol}`}
              className="cursor-pointer transition-opacity duration-150"
              opacity={hovered && !isSel ? 0.32 : 0.96}
              onMouseEnter={() => setHovered(t)}
              onClick={() => onSelectTheme(t.theme_symbol)}
            >
              <line
                x1={cx}
                y1={cy}
                x2={labelBox.edgeX}
                y2={labelBox.edgeY}
                stroke={isSel ? pal.gold : pal.pillStroke}
                strokeWidth="0.85"
                strokeOpacity="0.65"
              />
              <rect
                x={labelBox.x}
                y={labelBox.y}
                width={labelBox.w}
                height={labelBox.h}
                rx={4.5}
                fill={pal.pillBg}
                stroke={isSel ? pal.gold : pal.pillStroke}
                strokeWidth={isSel ? 1.1 : 0.7}
              />
              <circle cx={labelBox.x + 4.5} cy={labelBox.y + labelBox.h / 2} r={1.9} fill={dotCol} />
              <text
                x={labelBox.anchor === "middle" ? labelBox.tx + 2.2 : labelBox.anchor === "start" ? labelBox.x + 9 : labelBox.tx}
                y={labelBox.ty}
                textAnchor={labelBox.anchor}
                fill={isSel ? pal.ink : pal.axis}
                fontSize="9.2"
                fontWeight={isSel ? "700" : "600"}
              >
                {shortLbl}
              </text>
            </g>
          );
        })}

        {/* Layer 3: Floating Glass Hover HUD Card */}
        {hovered && hoveredNode && (() => {
          const l1 = `${hovered.theme_name}  ${fmtPct(hovered.pct_chg)}`;
          const l2 = `5日 ${fmtPct(hovered.cum_5d_pct ?? hovered.pct_chg)} · 净流 ${hovered.main_net_yi >= 0 ? "+" : ""}${hovered.main_net_yi.toFixed(1)}亿 · ${hovered.zt_count}涨停`;
          const bw = Math.max(178, Math.max(l1.length * 8.2, l2.length * 6.9) + 22);
          const bh = 40;
          const bx = Math.max(c.padL + 6, Math.min(c.padL + c.innerW - bw - 6, hoveredNode.cx - bw / 2));
          const aboveY = hoveredNode.cy - hoveredNode.r - bh - 10;
          const by =
            aboveY < c.padT + 4
              ? Math.min(c.padT + c.innerH - bh - 4, hoveredNode.cy + hoveredNode.r + 10)
              : aboveY;
          const accent =
            hoveredNode.quadKey === "mainline"
              ? pal.up
              : hoveredNode.quadKey === "start"
              ? pal.optic
              : hoveredNode.quadKey === "diverge"
              ? pal.gold
              : pal.down;

          return (
            <g pointerEvents="none">
              <rect
                x={bx}
                y={by}
                width={bw}
                height={bh}
                rx={7}
                fill={pal.tooltipBg}
                stroke={accent}
                strokeWidth="1.2"
              />
              <rect x={bx} y={by + 6} width={3} height={bh - 12} rx={1.5} fill={accent} />
              <text x={bx + 10} y={by + 16} fill="#f8fafc" fontSize="10.5" fontWeight="700">
                {hovered.theme_name}{" "}
                <tspan fill={hovered.pct_chg >= 0 ? "#ff6b78" : "#34d399"} fontFamily="'JetBrains Mono', monospace">
                  {fmtPct(hovered.pct_chg)}
                </tspan>
              </text>
              <text x={bx + 10} y={by + 31.5} fill="#cbd5e1" fontSize="9.4" fontFamily="'JetBrains Mono', monospace">
                {l2}
              </text>
            </g>
          );
        })()}
      </svg>
    );
  };

  if (sample.length === 0) {
    return (
      <div className="flex h-full items-center justify-center text-xs text-ink2">
        暂无题材象限数据
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Compact Telemetry & Mode Bar */}
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[10.5px]">
        <div className="flex flex-wrap items-center gap-2 text-ink2">
          {active && (
            <>
              <span className="font-bold text-ink1">{active.theme_name}</span>
              <span className="rounded border border-up/40 bg-up/12 px-1.5 py-0.5 text-[9.5px] font-semibold text-up">
                {active.quadrant_tag || "活跃题材"}
              </span>
              <span className="font-mono-num">
                5日{" "}
                <b className={(active.cum_5d_pct ?? 0) >= 0 ? "text-up" : "text-down"}>
                  {fmtPct(active.cum_5d_pct ?? active.pct_chg)}
                </b>
              </span>
              <span className="font-mono-num">
                今日 <b className={active.pct_chg >= 0 ? "text-up" : "text-down"}>{fmtPct(active.pct_chg)}</b>
              </span>
              <span className="font-mono-num">
                净流{" "}
                <b className={active.main_net_yi >= 0 ? "text-up" : "text-down"}>
                  {active.main_net_yi >= 0 ? "+" : ""}
                  {active.main_net_yi.toFixed(1)}亿
                </b>
              </span>
              <span className="font-mono-num font-bold text-gold">{active.zt_count}涨停</span>
            </>
          )}
        </div>

        <div className="flex items-center gap-1.5 text-[10px]">
          <div className="flex items-center gap-0.5 rounded-md border border-hairline bg-subtle p-0.5">
            <button
              type="button"
              onClick={() => setYMetric("net")}
              className={`rounded px-1.5 py-0.5 font-medium ${
                yMetric === "net" ? "bg-panel font-semibold text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              纵轴:资金净流
            </button>
            <button
              type="button"
              onClick={() => setYMetric("pct")}
              className={`rounded px-1.5 py-0.5 font-medium ${
                yMetric === "pct" ? "bg-panel font-semibold text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              纵轴:今日涨幅
            </button>
          </div>

          <button
            type="button"
            onClick={() => setFullscreen(true)}
            title="全屏放大主线象限星图"
            className="flex items-center gap-0.5 rounded-md border border-hairline bg-panel px-1.5 py-0.5 text-ink2 transition-colors hover:border-optic/60 hover:text-ink1"
          >
            <Maximize2 className="h-3 w-3" />
          </button>

          <button
            type="button"
            disabled={exporting}
            onClick={handleExportPng}
            title="导出 2 倍高清 PNG 星图"
            className="flex items-center gap-0.5 rounded-md border border-hairline bg-panel px-1.5 py-0.5 text-ink2 transition-colors hover:border-gold/60 hover:text-gold disabled:opacity-40"
          >
            <Download className="h-3 w-3" />
          </button>
        </div>
      </div>

      {/* Main Star-Map SVG */}
      <div className="min-h-0 flex-1">{renderSvg(layout, svgRef, "main")}</div>

      {/* Fullscreen High-Res Star Map Dialog */}
      <Dialog.Root open={fullscreen} onOpenChange={setFullscreen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm" />
          <Dialog.Content
            aria-describedby={undefined}
            className="glass-surface pgc-pop-in fixed inset-4 z-50 mx-auto flex max-w-[1320px] flex-col overflow-hidden rounded-2xl border border-line-strong shadow-2xl outline-none"
          >
            <div className="flex items-center justify-between border-b border-hairline bg-panel px-4 py-2.5">
              <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
                <Compass className="h-4 w-4 text-up" />
                全市场主线象限星图（点击任意星辰锁定成分股阵型）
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
              {fullLayout && (
                <div className="h-full min-h-[480px]">{renderSvg(fullLayout, fullSvgRef, "full")}</div>
              )}
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
