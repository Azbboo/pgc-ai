import type { AnatomyPartItem, AtlasColorMode, ColorScheme } from "@/types/terminal";

export interface PartHeatStyle {
  hex: string;
  glowHex: string;
  emissiveIntensity: number;
  opacityDim: number;
  metricTag: string;
  tierHint: string;
}

export interface ColorModeOption {
  key: AtlasColorMode;
  label: string;
  shortLabel: string;
  desc: string;
}

export const ATLAS_COLOR_MODES: ColorModeOption[] = [
  {
    key: "today_pct",
    label: "当日涨幅热力",
    shortLabel: "当日热力",
    desc: "按部位当日均值涨幅连续着色，直观定位当日领涨与分歧环节",
  },
  {
    key: "cum_5d",
    label: "近5日累计热力",
    shortLabel: "5日热力",
    desc: "按近 5 个交易日累计涨幅着色，区分本轮主升前排与低位落后分支",
  },
  {
    key: "laggard_ambush",
    label: "相对滞涨高亮",
    shortLabel: "滞涨高亮",
    desc: "高亮五日涨幅明显落后赛道均值的环节",
  },
  {
    key: "structural",
    label: "工业结构原色",
    shortLabel: "结构原色",
    desc: "恢复清爽金属/类别区分色，便于纯看整机装配结构与成本占比",
  },
];

function lerpChannel(a: number, b: number, t: number): number {
  return Math.round(a + (b - a) * Math.max(0, Math.min(1, t)));
}

function mixHex(hexA: string, hexB: string, t: number): string {
  const a = parseInt(hexA.slice(1), 16);
  const b = parseInt(hexB.slice(1), 16);
  const r = lerpChannel((a >> 16) & 255, (b >> 16) & 255, t);
  const g = lerpChannel((a >> 8) & 255, (b >> 8) & 255, t);
  const bl = lerpChannel(a & 255, b & 255, t);
  return `#${((1 << 24) + (r << 16) + (g << 8) + bl).toString(16).slice(1)}`;
}

function structuralHex(accent: string, isDark: boolean): string {
  if (accent === "emerald") return isDark ? "#10B981" : "#16A34A";
  if (accent === "gold") return isDark ? "#F59E0B" : "#D97706";
  if (accent === "up") return isDark ? "#F23645" : "#DC2626";
  if (accent === "purple") return isDark ? "#A855F7" : "#7C3AED";
  return isDark ? "#38BDF8" : "#2563EB";
}

function divergingRamp(
  val: number,
  maxNeg: number,
  maxPos: number,
  colorScheme: ColorScheme,
  isDark: boolean
): { hex: string; intensity: number } {
  const upStrong = colorScheme === "red-up" ? "#F23645" : "#089981";
  const upMid = colorScheme === "red-up" ? "#F59E0B" : "#34D399";
  const downStrong = colorScheme === "red-up" ? "#089981" : "#F23645";
  const downMid = colorScheme === "red-up" ? "#2DD4BF" : "#FB7185";
  const neutral = isDark ? "#64748B" : "#94A3B8";

  if (!Number.isFinite(val)) return { hex: neutral, intensity: 0.25 };
  if (val >= 0) {
    const t = Math.min(1, val / Math.max(0.5, maxPos));
    if (t < 0.42) {
      return { hex: mixHex(neutral, upMid, t / 0.42), intensity: 0.28 + t * 0.65 };
    }
    return { hex: mixHex(upMid, upStrong, (t - 0.42) / 0.58), intensity: 0.52 + t * 0.55 };
  }
  const t = Math.min(1, Math.abs(val) / Math.max(0.5, Math.abs(maxNeg)));
  if (t < 0.45) {
    return { hex: mixHex(neutral, downMid, t / 0.45), intensity: 0.24 + t * 0.45 };
  }
  return { hex: mixHex(downMid, downStrong, (t - 0.45) / 0.55), intensity: 0.42 + t * 0.45 };
}

/** Compute real-time heatmap styling for a single part across 3D PBR, 2D SVG, Geo Map & Macro Flow. */
export function computePartHeatStyle(
  part: AnatomyPartItem,
  mode: AtlasColorMode,
  colorScheme: ColorScheme,
  isDark: boolean
): PartHeatStyle {
  const metric = mode === "today_pct" ? part.pct_chg : mode === "cum_5d" ? part.cum_5d_pct : part.lag_vs_track_5d;
  if (mode !== "structural" && !Number.isFinite(metric)) {
    const hex = isDark ? "#64748B" : "#94A3B8";
    return { hex, glowHex: hex, emissiveIntensity: 0, opacityDim: 0.6, metricTag: "待核验", tierHint: "当前周期样本不足" };
  }
  const pct = part.pct_chg ?? 0;
  const cum5 = part.cum_5d_pct ?? 0;
  const lag5 = part.lag_vs_track_5d ?? 0;

  if (mode === "structural") {
    const hex = structuralHex(part.accent, isDark);
    return {
      hex,
      glowHex: hex,
      emissiveIntensity: 0.42,
      opacityDim: 1,
      metricTag: `占 ${part.cost_share_pct}%`,
      tierHint: part.tier_label,
    };
  }

  if (mode === "laggard_ambush") {
    if (lag5 >= 2.5) {
      return {
        hex: isDark ? "#38BDF8" : "#0284C7",
        glowHex: "#38BDF8",
        emissiveIntensity: 0.96,
        opacityDim: 1,
        metricTag: `滞涨 ${lag5.toFixed(1)}%`,
        tierHint: "落后赛道较多",
      };
    }
    if (lag5 >= 0.8) {
      return {
        hex: "#F59E0B",
        glowHex: "#FBBF24",
        emissiveIntensity: 0.72,
        opacityDim: 0.94,
        metricTag: `滞涨 ${lag5.toFixed(1)}%`,
        tierHint: "落后赛道",
      };
    }
    return {
      hex: isDark ? "#475569" : "#94A3B8",
      glowHex: "#64748B",
      emissiveIntensity: 0.16,
      opacityDim: 0.42,
      metricTag: lag5 < 0 ? `超涨 ${Math.abs(lag5).toFixed(1)}%` : "基本同步",
      tierHint: "同步或领先赛道",
    };
  }

  if (mode === "cum_5d") {
    const { hex, intensity } = divergingRamp(cum5, -8, 24, colorScheme, isDark);
    const sign = cum5 > 0 ? "+" : "";
    return {
      hex,
      glowHex: hex,
      emissiveIntensity: intensity,
      opacityDim: 1,
      metricTag: `5日 ${sign}${cum5.toFixed(1)}%`,
      tierHint: part.stage_label,
    };
  }

  // Default: today_pct
  const { hex, intensity } = divergingRamp(pct, -3.5, 4.5, colorScheme, isDark);
  const sign = pct > 0 ? "+" : "";
  return {
    hex,
    glowHex: hex,
    emissiveIntensity: intensity,
    opacityDim: 1,
    metricTag: `${sign}${pct.toFixed(2)}%`,
    tierHint: part.stage_label,
  };
}

export function getAtlasLegend(
  mode: AtlasColorMode,
  colorScheme: ColorScheme
): { title: string; gradientCss: string; labels: [string, string, string] } {
  const isRedUp = colorScheme === "red-up";
  const downHex = isRedUp ? "#089981" : "#F23645";
  const midWarm = isRedUp ? "#F59E0B" : "#34D399";
  const upHex = isRedUp ? "#F23645" : "#089981";

  if (mode === "structural") {
    return {
      title: "结构部位区隔色",
      gradientCss: "linear-gradient(90deg, #38BDF8, #10B981, #F59E0B, #F23645, #A855F7)",
      labels: ["感知/材料", "核心传动", "高价值量"],
    };
  }
  if (mode === "laggard_ambush") {
    return {
      title: "5日涨幅与赛道差距",
      gradientCss: "linear-gradient(90deg, #64748B 0%, #F59E0B 52%, #38BDF8 100%)",
      labels: ["已超涨(压暗)", "小幅滞涨", "显著滞涨(高亮)"],
    };
  }
  if (mode === "cum_5d") {
    return {
      title: "近 5 日累计涨幅色阶",
      gradientCss: `linear-gradient(90deg, ${downHex} 0%, #94A3B8 35%, ${midWarm} 68%, ${upHex} 100%)`,
      labels: ["-8% 回调", "0% 横盘", "+24%+ 主升"],
    };
  }
  return {
    title: "当日涨幅色阶",
    gradientCss: `linear-gradient(90deg, ${downHex} 0%, #94A3B8 42%, ${midWarm} 72%, ${upHex} 100%)`,
    labels: ["-3.5% 走弱", "0% 平盘", "+4.5%+ 领涨"],
  };
}
