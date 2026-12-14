import type {
  SectorConstituentItem,
  SectorLifecycleStage,
  SectorResonanceItem,
  SectorTrack,
} from "@/lib/sectorResonanceApi";

export const TRACKS: { id: SectorTrack; label: string; description: string }[] = [
  { id: "all", label: "全部", description: "短线与趋势可重合，阶段由全榜共振判断" },
  { id: "short", label: "短线", description: "当日至少 1 只成分股封住涨停" },
  { id: "trend", label: "趋势", description: "站上 20 日线，5 日与 20 日均跑赢大盘" },
  { id: "emerging", label: "早期", description: "进入共振前五，出现起势信号，仍待确认" },
  { id: "confirmed", label: "正式", description: "进入共振前五，强度、趋势与扩散达到发酵标准" },
  { id: "rotation", label: "轮动", description: "观察期内，3 日排名上升且当日跑赢大盘" },
  { id: "crowded", label: "拥挤", description: "超额偏高、放量拥挤或高潮后转弱" },
];

export const STAGE_NAMES: Record<SectorLifecycleStage, string> = {
  EMERGING: "早期起势",
  FERMENTING: "正式主线",
  CROWDED: "拥挤过热",
  NEUTRAL: "轮动观察",
};

export function stageName(row: SectorResonanceItem) {
  if (row.history_count != null && row.history_count < 21) return "样本不足";
  if (row.discovery_tracks?.includes("rotation")) return "轮动走强";
  if (row.discovery_tracks && row.lifecycle_stage === "NEUTRAL") return "观察中";
  return STAGE_NAMES[row.lifecycle_stage] || "待核实";
}

export function tone(n?: number) {
  return n == null || !Number.isFinite(n) || n === 0 ? "text-ink2" : n > 0 ? "text-up" : "text-down";
}

export function nextOffset(page: { has_more?: boolean; offset?: number }, length: number) {
  if (!page.has_more || page.offset == null || !length) return undefined;
  return page.offset + length;
}

export function signedFlow(v?: number) {
  if (v == null || !Number.isFinite(v)) return "—";
  if (v === 0) return "0.00亿";
  return (v > 0 ? "+" : "") + v.toFixed(2) + "亿";
}

export type StockSortKey = "pct_chg" | "ret_5d_pct" | "mf_net_yi" | "amount_yi" | "vol_ratio_5d" | "boards";

export function stockMeasure(s: SectorConstituentItem, field: StockSortKey) {
  if (field === "mf_net_yi" && (s.has_mf === false || (s.has_mf == null && !s.mf_net_yi))) return undefined;
  if (field === "ret_5d_pct" && s.has_ret_5d === false) return undefined;
  if (field === "vol_ratio_5d" && s.has_vol_5d === false) return undefined;
  return Number.isFinite(s[field]) ? s[field] : undefined;
}

export function sortStocks(items: SectorConstituentItem[], field: StockSortKey, ascending: boolean) {
  return [...items].sort((a, b) => {
    const left = stockMeasure(a, field);
    const right = stockMeasure(b, field);
    if (left == null || right == null) return Number(left == null) - Number(right == null);
    return ascending ? left - right : right - left;
  });
}

export function roleLabel(tag?: string) {
  return tag === "20cm弹性" ? "高弹性" : tag || "板块成员";
}

export function missingSectorMessage(coverage: string | undefined, targetMissing: boolean, failed: boolean) {
  if (coverage === "no_members") return "缺少当日可核对的板块名录，后来的分类不会用于回看。";
  if (coverage === "thin") return "板块有效成分不足 5 只，暂不计算排名。";
  if (coverage === "no_quotes") return "所选交易日缺少全市场收盘记录。";
  if (!targetMissing) return "";
  return failed ? "所选板块暂时无法读取。" : "当前日期和筛选范围内无法确定所选板块，请从榜单重新选择。";
}
