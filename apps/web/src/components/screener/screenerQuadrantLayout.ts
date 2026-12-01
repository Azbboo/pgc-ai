import type { StrategyArenaPickItem, StrategyQuadrantSpec } from "@/types/terminal";

export interface LabelBox {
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

export interface PlacedNode {
  item: StrategyArenaPickItem;
  rank: number;
  cx: number;
  cy: number;
  r: number;
  labelBox: LabelBox | null;
}

export interface ScreenerQuadrantPalette {
  bgStart: string;
  bgEnd: string;
  frameStroke: string;
  pillBg: string;
  pillStroke: string;
  grid: string;
  zeroLine: string;
  axis: string;
  ink: string;
  up: string;
  upLight: string;
  upDeep: string;
  down: string;
  gold: string;
  goldLight: string;
  goldDeep: string;
  optic: string;
  opticLight: string;
  opticDeep: string;
  sweetStroke: string;
  sweetHatch: string;
  tooltipBg: string;
}

export interface ScreenerQuadrantLayout {
  W: number;
  H: number;
  padL: number;
  padR: number;
  padT: number;
  padB: number;
  innerW: number;
  innerH: number;
  mapX: (v: number) => number;
  mapY: (v: number) => number;
  sx: number;
  sy: number;
  sw: number;
  sh: number;
  nodes: PlacedNode[];
  xTicks: number[];
  yTicks: number[];
  zeroX: number | null;
  zeroY: number | null;
}

export function fmtAxisNum(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 100) return v.toFixed(0);
  if (abs >= 10) return v.toFixed(1);
  return v.toFixed(1);
}

export function buildScreenerQuadrantPalette(isLight: boolean): ScreenerQuadrantPalette {
  return {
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
  };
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

export function buildScreenerQuadrantLayout(opts: {
  visibleItems: StrategyArenaPickItem[];
  allItems: StrategyArenaPickItem[];
  quadrant: StrategyQuadrantSpec;
  tall: boolean;
  isLarge: boolean;
}): ScreenerQuadrantLayout {
  const { visibleItems, allItems, quadrant, tall, isLarge } = opts;
  const W = isLarge ? 1040 : 880;
  const H = isLarge ? 520 : tall ? 420 : 340;
  const padL = 58;
  const padR = 30;
  const padT = 30;
  const padB = 42;
  const innerW = W - padL - padR;
  const innerH = H - padT - padB;

  const source = visibleItems.length > 0 ? visibleItems : allItems.slice(0, 1);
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
      Math.min(
        baseMin + baseSpan,
        baseMin + Math.sqrt(Math.max(item.quadrant.size, 0.5) / maxSize) * baseSpan
      )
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
}
