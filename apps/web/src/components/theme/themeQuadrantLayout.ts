import type { ThemeRadarItem } from "@/types/terminal";

export interface ThemeLabelBox {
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

export type ThemeQuadKey = "mainline" | "start" | "diverge" | "weak";

export interface ThemeQuadrantNode {
  t: ThemeRadarItem;
  idx: number;
  xv: number;
  yv: number;
  cx: number;
  cy: number;
  r: number;
  quadKey: ThemeQuadKey;
  tag: string;
  shortLbl: string;
  labelBox: ThemeLabelBox | null;
}

export interface ThemeQuadrantPalette {
  bgStart: string;
  bgEnd: string;
  frameStroke: string;
  pillBg: string;
  pillStroke: string;
  grid: string;
  cross: string;
  axis: string;
  ink: string;
  up: string;
  upLight: string;
  upDeep: string;
  down: string;
  downLight: string;
  downDeep: string;
  gold: string;
  goldLight: string;
  goldDeep: string;
  optic: string;
  opticLight: string;
  opticDeep: string;
  tooltipBg: string;
}

export interface ThemeQuadrantLayout {
  W: number;
  H: number;
  padL: number;
  padR: number;
  padT: number;
  padB: number;
  innerW: number;
  innerH: number;
  midX: number;
  midY: number;
  mapX: (v: number) => number;
  mapY: (v: number) => number;
  xTicks: number[];
  yTicks: number[];
  qCounts: Record<ThemeQuadKey, number>;
  nodes: ThemeQuadrantNode[];
}

export function fmtThemeTick(v: number, unit: string): string {
  const s = Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1);
  return `${v > 0 ? "+" : ""}${s}${unit}`;
}

export function buildThemeQuadrantPalette(isLight: boolean): ThemeQuadrantPalette {
  return {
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
    downDeep: "#065f46",
    gold: isLight ? "#d97706" : "#f59e0b",
    goldLight: isLight ? "#fbbf24" : "#fde68a",
    goldDeep: isLight ? "#92400e" : "#b45309",
    optic: isLight ? "#0284c7" : "#38bdf8",
    opticLight: isLight ? "#38bdf8" : "#93e2ff",
    opticDeep: isLight ? "#075985" : "#0369a1",
    tooltipBg: isLight ? "rgba(15,23,42,0.94)" : "rgba(10,16,28,0.95)",
  };
}

export function buildThemeQuadrantLayout(opts: {
  sample: ThemeRadarItem[];
  yMetric: "net" | "pct";
  selectedSym: string;
  isLarge: boolean;
}): ThemeQuadrantLayout {
  const { sample, yMetric, selectedSym, isLarge } = opts;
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
    const r = Math.max(
      minR,
      Math.min(minR + spanR, minR + Math.sqrt(Math.max(t.zt_count, 0.4) / maxZt) * spanR)
    );
    const quadKey: ThemeQuadKey =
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

  const qCounts: Record<ThemeQuadKey, number> = {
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
      (o) =>
        box.x < o.x + o.w + 2.5 &&
        box.x + box.w + 2.5 > o.x &&
        box.y < o.y + o.h + 2 &&
        box.y + box.h + 2 > o.y
    );

  let labeled = 0;
  const maxLabels = isLarge ? 18 : 11;
  const nodes: ThemeQuadrantNode[] = pts.map((p) => {
    const shortLbl = p.t.theme_name.length > 6 ? `${p.t.theme_name.slice(0, 6)}…` : p.t.theme_name;
    const lw = Math.max(40, shortLbl.length * 9.8 + 12);
    const lh = 15;
    const gap = 5;
    let labelBox: ThemeLabelBox | null = null;
    if (labeled < maxLabels || p.t.theme_symbol === selectedSym) {
      const cands: ThemeLabelBox[] = [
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
}
