import type { EmotionCycleBar } from "@/types/terminal";

export const modes = { breadth: "涨跌家数", limit: "涨跌停", amount: "成交额" } as const;
export type ReviewMode = keyof typeof modes;

const count = (n: number | null) => (n != null && Number.isFinite(n) && n >= 0 ? n : null);
const negative = (n: number | null) => (count(n) == null ? null : n ? -n : 0);

export function reviewSeries(rows: EmotionCycleBar[], mode: ReviewMode) {
  const temp = rows.map((r) => (r.temp != null && r.temp <= 100 ? count(r.temp) : null));
  const up = rows.map((r) =>
    count(mode === "breadth" ? r.up_count : mode === "limit" ? r.zt_count : r.turnover_yi)
  );
  const down =
    mode === "amount" ? null : rows.map((r) => negative(mode === "breadth" ? r.down_count : r.dt_count));
  const coverage = up.filter((n, i) => n != null && (!down || down[i] != null)).length;
  const days = temp.filter((t) => t != null).length;
  return {
    temp,
    days,
    up,
    down,
    coverage,
    positive: mode === "breadth" ? "上涨" : mode === "limit" ? "涨停" : "成交额",
    negative: mode === "breadth" ? "下跌" : "跌停",
    empty: !days && !up.some((n) => n != null) && !down?.some((n) => n != null),
  };
}

/** Keep days with partial evidence in the original order and leave gaps where needed. */
export function reviewDescription(rows: EmotionCycleBar[], mode: ReviewMode) {
  const { temp, up, down, positive, negative } = reviewSeries(rows, mode);
  return rows.map((row, i) => {
    const units = mode === "amount" ? "亿" : "家";
    const parts = [
      row.iso,
      temp[i] == null ? "情绪待补" : "温度 " + temp[i] + "°",
      positive + (up[i] == null ? "待补" : " " + up[i] + units),
    ];
    if (down) parts.push(negative + (down[i] == null ? "待补" : " " + Math.abs(down[i]!) + "家"));
    return parts.join("　");
  });
}
