import type { ApiRuleAllowance, ApiRunningRule } from "@pgc-ai/api-contract";
import { labelThreshold, ruleNames } from "@/components/us/ruleInput";

const domestic: Record<string, string> = {
  PRICE_ABOVE: "股价达到",
  PRICE_BELOW: "股价回落至",
  STOP_LOSS: "跌至止损价",
  PCT_SURGE: "涨幅达到",
  VOL_SPIKE: "量比达到",
};
export function condition(row: ApiRunningRule) {
  const kind = row.kind;
  if (kind in domestic) {
    const unit = kind === "PCT_SURGE" ? "%" : kind === "VOL_SPIKE" ? " 倍" : " 元";
    return domestic[kind] + " " + row.threshold.toFixed(2) + unit;
  }
  return (
    (ruleNames[kind as keyof typeof ruleNames] || "提醒阈值") + " " + labelThreshold(kind, row.threshold)
  );
}

export function moveRule(rows: ApiRunningRule[], index: number, at: number) {
  if (index < 0 || index >= rows.length || at < 0 || at >= rows.length || index === at) return rows;
  const ordered = [...rows];
  ordered.splice(at, 0, ordered.splice(index, 1)[0]);
  return ordered;
}

export function rulePreview(rows: ApiRunningRule[], period: ApiRuleAllowance) {
  const states = new Map<string, string>();
  let live = 0,
    paused = 0;
  for (const row of rows) {
    let message = row.inactive;
    if (!message && period.at && row.expires && Date.parse(period.at) >= Date.parse(row.expires))
      message = "合约已到期";
    if (!message && period.cap !== null && live >= period.cap) {
      paused++;
      message = "超额暂停";
    }
    if (!message) live++;
    states.set(row.rule_id, message || "运行");
  }
  return { states, live, paused };
}
