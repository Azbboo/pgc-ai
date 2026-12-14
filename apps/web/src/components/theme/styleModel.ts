import type { ApiMarketStylePoint as Point, ApiStyleGroup as Group } from "@pgc-ai/api-contract";

export const byActivity = { high: "成交活跃", middle: "居中", low: "成交较少" };
export const byCap = { high: "大市值", middle: "中市值", low: "小市值" };

export function proportion(count: number, total: number) {
  return total > 0 && Number.isFinite(count) && count >= 0 && count <= total ? (count * 100) / total : null;
}

export function readings(p: Point) {
  const broad = proportion(p.advancing, p.size);
  const trend = proportion(p.above, p.tested);
  const rising = p.advancing * 2 > p.size;
  const falling = p.declining * 2 > p.size;
  const today = rising ? "多数收涨" : falling ? "多数收跌" : "涨跌分化";
  const trendText =
    trend == null
      ? "20 日样本不足"
      : trend === 50
        ? "半数站上 20 日线"
        : trend > 50
          ? "过半站上 20 日线"
          : "站上 20 日线的不足一半";
  const crossed = trend != null && ((trend > 50 && falling) || (trend < 50 && rising));
  return { broad, trend, today, trendText, crossed };
}

export function activityMessage(groups: Group[], names: typeof byActivity) {
  const first = groups.find((g) => g.side === "high"),
    last = groups.find((g) => g.side === "low");
  if (!first || !last) return "";
  const best = groups.reduce((a, b) => (a.share - a.prior_share >= b.share - b.prior_share ? a : b));
  const shift = Math.round((best.share - best.prior_share) * 1000) / 1000;
  const tied =
    groups.filter((g) => Math.round((g.share - g.prior_share) * 1000) === Math.round(shift * 1000)).length >
    1;
  const turnover =
    shift < 0.005
      ? "成交占比基本持平"
      : tied
        ? "多组的成交占比同步上升"
        : names[best.side] + "组成交占比上升 " + shift.toFixed(2) + " 个百分点";
  if (first.flow_pct == null || last.flow_pct == null)
    return turnover + "。两端主力净额覆盖不足，暂不比较净流入强弱。";
  const difference = first.flow_pct - last.flow_pct;
  if (Math.abs(difference) < 0.005) return turnover + "。两端主力净额占比接近。";
  const flow = names[difference > 0 ? "high" : "low"];
  return turnover + "。两端相比，" + flow + "组的主力净额占成交额比例较高。";
}
