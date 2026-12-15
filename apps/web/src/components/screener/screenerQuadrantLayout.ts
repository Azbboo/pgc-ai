import { fmtPct } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import type { ColorScheme, StrategyArenaPickItem, StrategyQuadrantSpec } from "@/types/terminal";

export interface LabelBox {
  x: number;
  y: number;
  w: number;
  h: number;
  edgeX: number;
  edgeY: number;
  elbowX: number;
  elbowY: number;
  nameText: string;
  pctText: string;
}

export interface PlacedNode {
  item: StrategyArenaPickItem;
  rank: number;
  rawCx: number;
  rawCy: number;
  cx: number;
  cy: number;
  r: number;
  labelBox: LabelBox | null;
}

export interface QuadrantZoneLabels {
  topLeft: string;
  topRight: string;
  bottomLeft: string;
  bottomRight: string;
}

export interface ScreenerQuadrantPalette {
  bgStart: string;
  bgEnd: string;
  quadTintAlt: string;
  frameStroke: string;
  pillBg: string;
  pillStroke: string;
  leaderStroke: string;
  grid: string;
  crosshair: string;
  zeroLine: string;
  axis: string;
  zoneWatermark: string;
  ink: string;
  up: string;
  upLabel: string;
  downLabel: string;
  opticInk: string;
  upLight: string;
  down: string;
  downLight: string;
  gold: string;
  goldLight: string;
  optic: string;
  opticLight: string;
  sweetFill: string;
  sweetStroke: string;
  sweetGuide: string;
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
  midX: number;
  midY: number;
  sx: number;
  sy: number;
  sw: number;
  sh: number;
  nodes: PlacedNode[];
  xTicks: number[];
  yTicks: number[];
  zeroX: number | null;
  zeroY: number | null;
  zoneLabels: QuadrantZoneLabels;
}

export function fmtAxisNum(v: number): string {
  if (!Number.isFinite(v)) return "0.0";
  const abs = Math.abs(v);
  if (abs >= 100) return v.toFixed(0);
  return v.toFixed(1);
}

export function resolveQuadrantZoneLabels(quadrant: StrategyQuadrantSpec): QuadrantZoneLabels {
  const xl = quadrant.x_label || "";
  const yl = quadrant.y_label || "";
  if (xl.includes("研究排序分")) {
    return { topLeft: "低分走强", topRight: "高分走强", bottomLeft: "低分回落", bottomRight: "高分回落" };
  }
  if (xl.includes("首封时间")) {
    return {
      topLeft: "早封强梯队",
      topRight: "午后跟风板",
      bottomLeft: "早封独苗板",
      bottomRight: "尾盘弱助攻",
    };
  }
  if (xl.includes("缩量比")) {
    return {
      topLeft: "极致缩量抗跌",
      topRight: "放量分歧震荡",
      bottomLeft: "缩量深调回踩",
      bottomRight: "放量走弱回避",
    };
  }
  if (xl.includes("偏离")) {
    return {
      topLeft: "回踩均线强趋势",
      topRight: "偏离均线加速",
      bottomLeft: "跌破均线转弱",
      bottomRight: "偏离均线滞涨",
    };
  }
  if (yl.includes("承接倍数")) {
    return {
      topLeft: "轻筹反包试盘",
      topRight: "放量弱转强共振",
      bottomLeft: "缩量弱反抽",
      bottomRight: "小涨放量分歧",
    };
  }
  if (xl.includes("红开幅度")) {
    return {
      topLeft: "微红开强承接",
      topRight: "高开弱转强确认",
      bottomLeft: "低平开弱修复",
      bottomRight: "高开兑现谨防",
    };
  }
  return {
    topLeft: "缩量控盘上攻",
    topRight: "放量主升共振",
    bottomLeft: "缩量横盘观察",
    bottomRight: "放量滞涨分歧",
  };
}

export function buildScreenerQuadrantPalette(
  isLight: boolean,
  colorScheme: ColorScheme = "red-up"
): ScreenerQuadrantPalette {
  const pal = getThemeColors(isLight ? "daylight" : "midnight", colorScheme);
  return {
    bgStart: isLight ? "#f8fafc" : "#0a0f18",
    bgEnd: isLight ? "#f1f5f9" : "#070b12",
    quadTintAlt: isLight ? "rgba(15,23,42,0.022)" : "rgba(148,163,184,0.024)",
    frameStroke: pal.frameStroke,
    pillBg: isLight ? "rgba(255,255,255,0.92)" : "rgba(11,17,28,0.88)",
    pillStroke: isLight ? "rgba(15,23,42,0.14)" : "rgba(148,163,184,0.22)",
    leaderStroke: isLight ? "rgba(71,85,105,0.42)" : "rgba(148,163,184,0.38)",
    grid: pal.grid,
    crosshair: isLight ? "rgba(15,23,42,0.16)" : "rgba(148,163,184,0.2)",
    zeroLine: isLight ? "rgba(15,23,42,0.22)" : "rgba(148,163,184,0.28)",
    axis: pal.axisText,
    zoneWatermark: pal.axisText,
    ink: isLight ? "#0f172a" : "#f8fafc",
    upLabel: isLight ? pal.upDeep : pal.upLight,
    downLabel: isLight ? pal.downDeep : pal.downLight,
    opticInk: pal.panelBg,
    up: pal.up,
    upLight: pal.upLight,
    down: pal.down,
    downLight: pal.downLight,
    gold: pal.gold,
    goldLight: pal.goldLight,
    optic: pal.optic,
    opticLight: pal.opticLight,
    sweetFill: isLight ? "rgba(217,119,6,0.065)" : "rgba(245,158,11,0.065)",
    sweetStroke: isLight ? "rgba(217,119,6,0.68)" : "rgba(245,158,11,0.68)",
    sweetGuide: isLight ? "rgba(217,119,6,0.22)" : "rgba(245,158,11,0.18)",
    tooltipBg: isLight ? "rgba(15,23,42,0.95)" : "rgba(8,13,23,0.96)",
  };
}

/** Minimal optical reticle deconfliction (preserves coordinate fidelity) + crisp micro-callout placement. */
function layoutOpticalReticleNodes(
  rawNodes: Array<{
    item: StrategyArenaPickItem;
    rank: number;
    rawCx: number;
    rawCy: number;
    cx: number;
    cy: number;
    r: number;
  }>,
  bounds: { minX: number; maxX: number; minY: number; maxY: number },
  maxLabels: number
): PlacedNode[] {
  const pts = rawNodes.map((n) => ({ ...n }));
  const maxDrift = 7;

  for (let iter = 0; iter < 14; iter++) {
    for (let i = 0; i < pts.length; i++) {
      for (let j = i + 1; j < pts.length; j++) {
        const a = pts[i];
        const b = pts[j];
        let dx = b.cx - a.cx;
        let dy = b.cy - a.cy;
        let dist = Math.hypot(dx, dy);
        const minDist = a.r + b.r + 5;
        if (dist < minDist) {
          if (dist < 0.01) {
            const angle = ((i * 7 + j * 13) % 12) * (Math.PI / 6);
            dx = Math.cos(angle);
            dy = Math.sin(angle);
            dist = 1;
          }
          const push = (minDist - dist) * 0.45;
          const nx = dx / dist;
          const ny = dy / dist;
          a.cx = Math.max(
            bounds.minX + a.r,
            Math.min(bounds.maxX - a.r, Math.max(a.rawCx - maxDrift, Math.min(a.rawCx + maxDrift, a.cx - nx * push)))
          );
          a.cy = Math.max(
            bounds.minY + a.r,
            Math.min(bounds.maxY - a.r, Math.max(a.rawCy - maxDrift, Math.min(a.rawCy + maxDrift, a.cy - ny * push)))
          );
          b.cx = Math.max(
            bounds.minX + b.r,
            Math.min(bounds.maxX - b.r, Math.max(b.rawCx - maxDrift, Math.min(b.rawCx + maxDrift, b.cx + nx * push)))
          );
          b.cy = Math.max(
            bounds.minY + b.r,
            Math.min(bounds.maxY - b.r, Math.max(b.rawCy - maxDrift, Math.min(b.rawCy + maxDrift, b.cy + ny * push)))
          );
        }
      }
    }
  }

  const occupied: Array<{ x: number; y: number; w: number; h: number }> = pts.map((p) => ({
    x: p.cx - p.r - 3,
    y: p.cy - p.r - 3,
    w: (p.r + 3) * 2,
    h: (p.r + 3) * 2,
  }));

  const overlaps = (box: { x: number; y: number; w: number; h: number }) =>
    occupied.some(
      (o) =>
        box.x < o.x + o.w + 2.5 &&
        box.x + box.w + 2.5 > o.x &&
        box.y < o.y + o.h + 2 &&
        box.y + box.h + 2 > o.y
    );

  const inBounds = (box: { x: number; y: number; w: number; h: number }) =>
    box.x >= bounds.minX &&
    box.x + box.w <= bounds.maxX &&
    box.y >= bounds.minY - 4 &&
    box.y + box.h <= bounds.maxY + 2;

  const placed: PlacedNode[] = [];
  let labelCount = 0;

  for (const p of pts) {
    let labelBox: LabelBox | null = null;
    if (labelCount < maxLabels) {
      const nameText = p.item.name.replace(/\s+/g, "");
      const pctText = fmtPct(p.item.pct_chg);
      const lw = Math.round(Math.max(66, nameText.length * 10.2 + pctText.length * 5.6 + 15));
      const lh = 16;
      const d = p.r + 7;

      const candidates: Array<{ x: number; y: number; edgeX: number; edgeY: number; elbowX: number; elbowY: number }> = [
        // Right
        { x: p.cx + d + 4, y: p.cy - lh / 2, edgeX: p.cx + d + 4, edgeY: p.cy, elbowX: p.cx + d, elbowY: p.cy },
        // Top-Right
        { x: p.cx + d + 2, y: p.cy - d - lh + 2, edgeX: p.cx + d + 2, edgeY: p.cy - d - lh / 2 + 2, elbowX: p.cx + d - 2, elbowY: p.cy - d - lh / 2 + 2 },
        // Bottom-Right
        { x: p.cx + d + 2, y: p.cy + d - 2, edgeX: p.cx + d + 2, edgeY: p.cy + d + lh / 2 - 2, elbowX: p.cx + d - 2, elbowY: p.cy + d + lh / 2 - 2 },
        // Left
        { x: p.cx - d - 4 - lw, y: p.cy - lh / 2, edgeX: p.cx - d - 4, edgeY: p.cy, elbowX: p.cx - d, elbowY: p.cy },
        // Top
        { x: p.cx - lw / 2, y: p.cy - d - lh - 2, edgeX: p.cx, edgeY: p.cy - d - 2, elbowX: p.cx, elbowY: p.cy - d },
        // Bottom
        { x: p.cx - lw / 2, y: p.cy + d + 2, edgeX: p.cx, edgeY: p.cy + d + 2, elbowX: p.cx, elbowY: p.cy + d },
        // Top-Left
        { x: p.cx - d - 2 - lw, y: p.cy - d - lh + 2, edgeX: p.cx - d - 2, edgeY: p.cy - d - lh / 2 + 2, elbowX: p.cx - d + 2, elbowY: p.cy - d - lh / 2 + 2 },
        // Bottom-Left
        { x: p.cx - d - 2 - lw, y: p.cy + d - 2, edgeX: p.cx - d - 2, edgeY: p.cy + d + lh / 2 - 2, elbowX: p.cx - d + 2, elbowY: p.cy + d + lh / 2 - 2 },
      ];

      for (const c of candidates) {
        const box = { x: c.x, y: c.y, w: lw, h: lh };
        if (inBounds(box) && !overlaps(box)) {
          labelBox = { ...c, w: lw, h: lh, nameText, pctText };
          occupied.push(box);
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
  const H = isLarge ? 520 : tall ? 420 : 336;
  const padL = 56;
  const padR = 28;
  const padT = 28;
  const padB = 40;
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
  const minX = rawMinX - spanX * 0.11;
  const maxX = rawMaxX + spanX * 0.14;
  const minY = rawMinY - spanY * 0.13;
  const maxY = rawMaxY + spanY * 0.16;

  const mapX = (v: number) => padL + ((v - minX) / Math.max(maxX - minX, 0.01)) * innerW;
  const mapY = (v: number) => padT + innerH - ((v - minY) / Math.max(maxY - minY, 0.01)) * innerH;

  const sx1 = Math.max(padL, Math.min(padL + innerW, mapX(quadrant.sweet_x[0])));
  const sx2 = Math.max(padL, Math.min(padL + innerW, mapX(quadrant.sweet_x[1])));
  const sy1 = Math.max(padT, Math.min(padT + innerH, mapY(quadrant.sweet_y[1])));
  const sy2 = Math.max(padT, Math.min(padT + innerH, mapY(quadrant.sweet_y[0])));

  const sx = Math.min(sx1, sx2);
  const sy = Math.min(sy1, sy2);
  const sw = Math.max(24, Math.abs(sx2 - sx1));
  const sh = Math.max(24, Math.abs(sy2 - sy1));

  // Optical quadrant reference crosshair anchored to median/center without hugging frame edges
  const sortedX = [...source.map((i) => i.quadrant.x)].sort((a, b) => a - b);
  const sortedY = [...source.map((i) => i.quadrant.y)].sort((a, b) => a - b);
  const medX = sortedX.length > 0 ? sortedX[Math.floor(sortedX.length / 2)] : (minX + maxX) / 2;
  const medY = sortedY.length > 0 ? sortedY[Math.floor(sortedY.length / 2)] : (minY + maxY) / 2;
  const midX = Math.max(padL + innerW * 0.28, Math.min(padL + innerW * 0.72, mapX(medX)));
  const midY = Math.max(padT + innerH * 0.28, Math.min(padT + innerH * 0.72, mapY(medY)));

  // Flat geometric reticle radii strictly capped at 4.0 ~ 6.2px (zero pool-ball / bubble bloat)
  const rawNodes = visibleItems.map((item, idx) => {
    const rawCx = mapX(item.quadrant.x);
    const rawCy = mapY(item.quadrant.y);
    const r =
      item.grade === "S"
        ? isLarge
          ? 6.2
          : 5.4
        : item.grade === "A"
        ? isLarge
          ? 5.0
          : 4.4
        : isLarge
        ? 4.4
        : 3.9;
    return { item, rank: idx + 1, rawCx, rawCy, cx: rawCx, cy: rawCy, r };
  });

  const nodes = layoutOpticalReticleNodes(
    rawNodes,
    {
      minX: padL + 6,
      maxX: padL + innerW - 6,
      minY: padT + 6,
      maxY: padT + innerH - 6,
    },
    isLarge ? 24 : 16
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
    midX,
    midY,
    sx,
    sy,
    sw,
    sh,
    nodes,
    xTicks,
    yTicks,
    zeroX,
    zeroY,
    zoneLabels: resolveQuadrantZoneLabels(quadrant),
  };
}
