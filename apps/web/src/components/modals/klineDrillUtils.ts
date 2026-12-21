import { getThemeColors } from "@/lib/themeColors";
import type { ColorScheme, OpticTheme, UniversalKlineBar } from "@/types/terminal";

export interface DrillTradeRecord {
  idx: number;
  dayLabel: string;
  side: "BUY" | "SELL";
  price: number;
  shares: number;
  pnlPct?: number;
}

export interface DrillEquityPoint {
  idx: number;
  eqPct: number;
  bhPct: number;
}

export interface DrillRankCard {
  rank: string;
  title: string;
  tone: string;
  comment: string;
}

export const DRILL_INIT_CASH = 100000;

export function syntheticTimeAt(idx: number): string {
  const base = new Date(Date.UTC(2021, 0, 4));
  const weeks = Math.floor(idx / 5);
  const rem = idx % 5;
  base.setUTCDate(base.getUTCDate() + weeks * 7 + rem);
  return base.toISOString().slice(0, 10);
}

export function isOneWordLimitUp(bar: UniversalKlineBar, limitPct: number): boolean {
  return bar.o === bar.h && bar.h === bar.l && bar.pctChg >= limitPct - 0.35;
}

export function isOneWordLimitDown(bar: UniversalKlineBar, limitPct: number): boolean {
  return bar.o === bar.h && bar.h === bar.l && bar.pctChg <= -(limitPct - 0.35);
}

export function gradeTraderRank(
  retPct: number,
  buyHoldPct: number,
  maxDdPct: number
): DrillRankCard {
  if (retPct >= 20 && retPct >= buyHoldPct - 3) {
    return {
      rank: "S 级",
      title: "游资格局大师",
      tone: "border-up/60 bg-up/20 text-up",
      comment: "既吃到了主升浪肉身，又拿捏住了洗盘节奏，已经具备一线游资格局盘感！",
    };
  }
  if (buyHoldPct <= -12 && retPct >= -2) {
    return {
      rank: "A+ 级",
      title: "铁血避雷空仓王",
      tone: "border-optic/60 bg-optic/20 text-optic",
      comment: "标的退潮大面却全身而退，懂得空仓防守的人在 A 股永远活得最久！",
    };
  }
  if (retPct > 2 && buyHoldPct - retPct >= 15) {
    return {
      rank: "B+ 级",
      title: "经典卖飞专业户",
      tone: "border-gold/60 bg-gold/20 text-gold",
      comment: "买点眼光不错却被洗盘吓跑，回头看看主升浪：强势股沿 5 日线不破不轻易下车！",
    };
  }
  if (retPct >= 8 && maxDdPct <= 12) {
    return {
      rank: "A 级",
      title: "犀利波段猎手",
      tone: "border-up/50 bg-up/15 text-up",
      comment: "节奏稳健、回撤控制漂亮，具备清晰的高盈亏比短线执行力。",
    };
  }
  if (retPct <= -10) {
    return {
      rank: "C 级",
      title: "接飞刀预警",
      tone: "border-down/60 bg-down/20 text-down",
      comment: "逆势补仓或破位扛单导致深幅回撤，切记破 10 日线 / 破位大阴线无条件止损！",
    };
  }
  return {
    rank: "B 级",
    title: "稳健节奏观察员",
    tone: "border-optic/45 bg-optic/15 text-optic",
    comment: "风控意识在线，可多练几局主升妖股浪，强化分歧转一致时的果断出手。",
  };
}

/** Paint live Equity vs Buy-Hold curve onto a high-DPI canvas. */
export function paintDrillEquityCanvas(
  canvas: HTMLCanvasElement,
  equityCurve: DrillEquityPoint[],
  totalRetPct: number,
  opticTheme: OpticTheme = "midnight",
  colorScheme: ColorScheme = "red-up"
): void {
  if (equityCurve.length === 0) return;
  const pal = getThemeColors(opticTheme, colorScheme);
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth || 300;
  const h = canvas.clientHeight || 110;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const padL = 32;
  const padR = 10;
  const padT = 12;
  const padB = 14;
  const plotW = Math.max(40, w - padL - padR);
  const plotH = Math.max(30, h - padT - padB);

  const vals = equityCurve.flatMap((p) => [p.eqPct, p.bhPct, 0]);
  const minV = Math.min(-3, ...vals);
  const maxV = Math.max(3, ...vals);
  const span = Math.max(1, maxV - minV);

  const xOf = (i: number) => padL + (i / Math.max(1, equityCurve.length - 1)) * plotW;
  const yOf = (v: number) => padT + ((maxV - v) / span) * plotH;

  const y0 = yOf(0);
  ctx.strokeStyle = "rgba(148,163,184,0.28)";
  ctx.setLineDash([3, 3]);
  ctx.beginPath();
  ctx.moveTo(padL, y0);
  ctx.lineTo(w - padR, y0);
  ctx.stroke();
  ctx.setLineDash([]);

  ctx.fillStyle = "#94a3b8";
  ctx.font = "500 11px 'JetBrains Mono', monospace";
  ctx.textAlign = "right";
  ctx.fillText(`${maxV.toFixed(0)}%`, padL - 4, padT + 4);
  ctx.fillText("0%", padL - 4, y0 + 3);
  ctx.fillText(`${minV.toFixed(0)}%`, padL - 4, h - padB + 2);

  ctx.strokeStyle = pal.opticRgba(0.55);
  ctx.lineWidth = 1.4;
  ctx.setLineDash([4, 3]);
  ctx.beginPath();
  equityCurve.forEach((p, i) => {
    if (i === 0) ctx.moveTo(xOf(i), yOf(p.bhPct));
    else ctx.lineTo(xOf(i), yOf(p.bhPct));
  });
  ctx.stroke();
  ctx.setLineDash([]);

  ctx.strokeStyle = totalRetPct >= 0 ? pal.up : pal.down;
  ctx.lineWidth = 2;
  ctx.beginPath();
  equityCurve.forEach((p, i) => {
    if (i === 0) ctx.moveTo(xOf(i), yOf(p.eqPct));
    else ctx.lineTo(xOf(i), yOf(p.eqPct));
  });
  ctx.stroke();
}
