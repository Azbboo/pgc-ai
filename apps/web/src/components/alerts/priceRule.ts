import type { MonitorRule } from "@/types/terminal";

export type RuleType = MonitorRule["rule_type"];

export const conditions = {
  PRICE_BELOW: { label: "回落到价", condition: "股价 ≤", unit: "元" },
  STOP_LOSS: { label: "防守提醒", condition: "股价 ≤", unit: "元" },
  PRICE_ABOVE: { label: "向上到价", condition: "股价 ≥", unit: "元" },
  PCT_SURGE: { label: "涨幅提醒", condition: "涨幅 ≥", unit: "%" },
  VOL_SPIKE: { label: "放量提醒", condition: "量比 ≥", unit: "倍" },
};

export const isEnabled = (rule: MonitorRule) => rule.enabled && !rule.plan_stale && !rule.over_limit_paused;
export function validThreshold(text: string) {
  return /^\d{1,6}(?:\.\d{1,2})?$/.test(text) && Number(text) >= 0.01 && Number(text) <= 999999;
}

export function conflict(rules: MonitorRule[], symbol: string, type: RuleType, threshold: number) {
  const rule = rules.find(
    (r) => r.symbol === symbol && r.rule_type === type && r.threshold === threshold && !r.plan_link
  );
  if (!rule) return "";
  return rule.over_limit_paused
    ? "这条提醒已超出额度，请调整保留顺序。"
    : rule.enabled
      ? "相同条件已开启，可在下方管理。"
      : "这条提醒已暂停，可在下方重新开启。";
}

/** Distances indicate the move needed from the observed value, never an inferred trigger. */
export function ruleComparison(rule: MonitorRule) {
  const kind = rule.rule_type;
  const threshold = rule.threshold;
  const actual =
    kind === "PCT_SURGE" ? rule.live_pct : kind === "VOL_SPIKE" ? rule.live_vol : rule.live_price;
  const pct = kind === "PCT_SURGE";
  const volume = kind === "VOL_SPIKE";
  const below = kind === "PRICE_BELOW" || kind === "STOP_LOSS";
  if (
    actual == null ||
    !Number.isFinite(actual) ||
    (!pct && actual <= 0) ||
    !Number.isFinite(threshold) ||
    threshold <= 0
  )
    return { mark: volume ? "量比待核" : pct ? "涨幅待核" : "价格待核", gap: "" };
  const mark = (volume ? "量比 " : pct ? "涨幅 " : "") + actual.toFixed(2) + conditions[kind].unit;
  if (below ? actual <= threshold : actual >= threshold) return { mark, gap: "快照符合条件" };
  const delta = threshold - actual;
  if (pct || volume) return { mark, gap: "还差 " + delta.toFixed(2) + (pct ? " 个百分点" : " 倍") };
  const distance = Math.abs((delta * 100) / actual);
  const gap = Number.isFinite(distance)
    ? (below ? "还需跌 " : "还需涨 ") + (distance < 0.005 ? "不足 0.01" : distance.toFixed(2)) + "%"
    : "";
  return { mark, gap };
}
