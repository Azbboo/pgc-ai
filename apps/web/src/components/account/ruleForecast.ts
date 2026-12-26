import type { ApiRuleAllowance, ApiRunningRule } from "@pgc-ai/api-contract";

const domestic: Record<string, string> = {
  PRICE_ABOVE: "股价达到",
  PRICE_BELOW: "股价回落至",
  STOP_LOSS: "跌至止损价",
  PCT_SURGE: "涨幅达到",
  VOL_SPIKE: "量比达到",
};

const extendedRuleNames: Record<string, string> = {
  STOCK_PRICE_ABOVE: "正股价达到上限",
  STOCK_PRICE_BELOW: "正股价达到下限",
  OPTION_PRICE_ABOVE: "权利金达到上限",
  OPTION_PRICE_BELOW: "权利金达到下限",
  OPTION_IV_ABOVE: "隐含波动率升至",
  OPTION_IV_BELOW: "隐含波动率降至",
  GEX_WALL_TOUCH: "触及关键墙位",
  ZERO_GAMMA_CROSS: "穿越零伽马位",
};

export function labelExtendedThreshold(kind: string, value: number) {
  const iv = kind.includes("_IV_");
  return iv ? Number((value * 100).toFixed(2)) + "%" : Number(value.toFixed(4)) + " 美元";
}

export function condition(row: ApiRunningRule) {
  const kind = row.kind;
  if (kind in domestic) {
    const unit = kind === "PCT_SURGE" ? "%" : kind === "VOL_SPIKE" ? " 倍" : " 元";
    return domestic[kind] + " " + row.threshold.toFixed(2) + unit;
  }
  return (extendedRuleNames[kind] || "提醒阈值") + " " + labelExtendedThreshold(kind, row.threshold);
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
