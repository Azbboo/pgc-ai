import type { AgentProposalItem } from "@/types/tradingAgent";
import { roundedTacticalDraft } from "@/components/workstation/tacticalModel";
import { validTicker } from "@/lib/routes";

export function proposalTactical(item: AgentProposalItem) {
  if (!["RISK_BOOK_PLAN", "RESEARCH_POOL_ADD"].includes(item.proposal_type)) return null;
  const payloadSymbol = prose(item.payload.symbol).toUpperCase();
  const symbol = prose(item.symbol).toUpperCase() || payloadSymbol;
  if (!validTicker(symbol, "CN_A") || (payloadSymbol && payloadSymbol !== symbol)) return null;
  const { strike_low: low, strike_high: high, stop_price: stop, target_price: target } = item.payload;
  if (typeof low !== "number" || typeof high !== "number" || typeof stop !== "number" || typeof target !== "number")
    return null;
  const levels = roundedTacticalDraft({ low, high, stop, target });
  return levels && { symbol, levels };
}

type Value = Record<string, unknown>;
export function row(value: unknown): Value {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Value) : {};
}
export function prose(raw: unknown) {
  return typeof raw === "string" && !/NaN|undefined|Infinity|\[object Object\]/i.test(raw) ? raw.trim() : "";
}
export function amount(n: unknown, unit = "元") {
  if (typeof n !== "number" || !Number.isFinite(n)) return "—";
  return (unit === "元" ? n.toFixed(2) : String(n)) + unit;
}

const clock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
export function stamp(iso: unknown) {
  const t = Date.parse(prose(iso));
  return Number.isFinite(t) ? clock.format(t) : "—";
}

export const stateNames: Record<string, string> = {
  PENDING: "待确认",
  REJECTED: "已忽略",
  EXPIRED: "已过期",
  ACCEPTED: "已确认",
  MODIFIED_ACCEPTED: "已修改并确认",
  REVERSED: "已撤销",
};
export function stateOf(item: AgentProposalItem, now: number) {
  return item.status === "PENDING" && item.expires_at && Date.parse(item.expires_at) <= now
    ? "EXPIRED"
    : item.status;
}

const condition: Record<string, [string, string]> = {
  STOP_LOSS: ["跌到防守价", "元"],
  PRICE_ABOVE: ["价格涨至", "元"],
  PRICE_BELOW: ["价格跌至", "元"],
  PCT_SURGE: ["涨幅达到", "%"],
  VOL_SPIKE: ["量比达到", "倍"],
};
export type Editable = { key: string; name: string; unit: string };
export function fields(item: AgentProposalItem): Editable[] {
  if (item.proposal_type === "MONITOR_RULE_CREATE") {
    const [name, unit] = condition[prose(item.payload.rule_type)] ?? ["提醒条件", ""];
    return [{ key: "threshold", name, unit }];
  }
  if (!["BATTLE_PLAN_UPSERT", "RISK_BOOK_PLAN"].includes(item.proposal_type)) return [];
  return [
    { key: "stop_price", name: "防守价", unit: "元" },
    { key: "strike_low", name: item.proposal_type === "RISK_BOOK_PLAN" ? "触发价" : "观察下沿", unit: "元" },
    { key: "strike_high", name: "观察上沿", unit: "元" },
    { key: "target_price", name: "目标价", unit: "元" },
    { key: "planned_pct", name: "计划比例", unit: "%" },
  ];
}

export function checkEdits(item: AgentProposalItem, draft: Record<string, string>) {
  const patch: Record<string, number> = {};
  for (const f of fields(item)) {
    const raw = draft[f.key];
    if (raw == null) continue;
    const n = Number(raw);
    if (
      !/^(?:\d{1,6}(?:\.\d{1,2})?|\.\d{1,2})$/.test(raw.trim()) ||
      !Number.isFinite(n) ||
      n < 0.01 ||
      n > 999999
    ) {
      return { error: f.name + "需要正数，最多两位小数" };
    }
    if (item.payload[f.key] !== n) patch[f.key] = n;
  }
  const p = { ...item.payload, ...patch };
  if (item.proposal_type === "RISK_BOOK_PLAN" || item.proposal_type === "BATTLE_PLAN_UPSERT") {
    const cap = item.risk_check.single_pos_cap_pct;
    if (typeof cap !== "number" || !(Number(p.planned_pct) > 0 && Number(p.planned_pct) <= cap))
      return { error: "计划比例不可超过单只上限 " + amount(cap, "%") };
    const [stop, low, high, target] = [p.stop_price, p.strike_low, p.strike_high, p.target_price].map(Number);
    if (!(0 < stop && stop < low && low <= high && high < target))
      return { error: "请按防守价、观察下沿、上沿、目标价从低到高填写" };
  }
  return { patch, error: "" };
}
