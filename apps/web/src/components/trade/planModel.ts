import type { ApiChangePlan, ApiCheckTerms, ApiPlanScenario, ApiPlanTerms } from "@pgc-ai/api-contract";
import type { ResearchNote } from "@/lib/researchNotesApi";
import type { EntryRef, Plan } from "./journal";

export type Terms = ApiPlanTerms;
export type Scenario = ApiPlanScenario;
export type PlanChange = ApiChangePlan["event"];
export type Result = ApiCheckTerms["results"][number];
export type Quoted = { price: number; day: string };
export type PlanRecord = {
  plan_id: string;
  revision: number;
  generation: number;
  version: string;
  name: string;
  recorded_at: string;
  terms_at?: string;
  entries?: EntryRef[];
  terms: Terms;
  action: PlanChange["action"];
  origin?: {
    selection?: import("@/lib/decisionSource").SavedSelection;
    id: string;
    source: string;
    goal: string;
    version: string;
  } | null;
  challenge?: import("./Challenge").Countercheck | null;
  report?: import("./planDraft").Report | null;
  preparation?: import("./planDraft").PreparationNote | null;
  restored_from?: number;
  note?: { title: string; thesis: string; counter_evidence: string } | null;
  checked_scenario?: number;
  checks: Record<
    string,
    {
      results: Result[];
      memo: string;
      alert?: ApiCheckTerms["alert"];
      checked_at: string;
      quote?: Quoted | null;
    }
  >;
};

export const levels = ["low", "high", "stop", "target"] as const;
export type Level = (typeof levels)[number];
export const levelLabel = { low: "观察下沿", high: "观察上沿", stop: "防守价", target: "目标价" };
export const horizonLabel = { short: "短线", trend: "趋势", general: "综合" };
export const resultLabel = { yes: "符合", no: "不符", unknown: "待核" };

export function newScenario(n: number): Scenario {
  return { label: n ? "情景 " + (n + 1) : "主要情景", conditions: [""], response: "" };
}

export function proposal(symbol: string, from?: Plan, note?: ResearchNote): Terms {
  if (from?.book) return from.book.terms;
  const scenario = newScenario(0);
  if (from) for (const k of levels) scenario[k] = from[k];
  return {
    symbol: from?.symbol ?? note?.symbol ?? symbol,
    goal: (from?.goal || note?.thesis || "").slice(0, 500),
    invalidation: (note?.counter || "").slice(0, 400),
    horizon: note?.horizon ?? "general",
    note_id: note?.id,
    primary: 0,
    scenarios: [scenario],
  };
}

export function dropScenario(terms: Terms, index: number): Terms {
  if (terms.scenarios.length <= 1 || !terms.scenarios[index]) return terms;
  const primary = terms.primary === index ? 0 : terms.primary - Number(index < terms.primary);
  return { ...terms, primary, scenarios: terms.scenarios.filter((_, i) => i !== index) };
}

export function planError(d: Terms) {
  if (!/^\d{6}\.(SH|SZ|BJ)$/.test(d.symbol)) return "请从搜索结果选一只股票";
  if (!d.goal.trim() || !d.invalidation.trim()) return "请写下判断和失效条件";
  if (!d.scenarios[d.primary] || d.scenarios.length > 4) return "请选择跟踪情景";
  const names = new Set<string>();
  for (const [i, s] of d.scenarios.entries()) {
    const which = "情景 " + (i + 1) + " · ";
    if (!s.label.trim() || s.label.length > 30 || names.has(s.label.trim()))
      return which + "请填写不同的名称";
    names.add(s.label.trim());
    const conditions = s.conditions.map((c) => c.trim());
    if (
      !conditions.length ||
      conditions.length > 6 ||
      conditions.some((c) => !c || c.length > 120) ||
      !s.response.trim()
    )
      return which + "请写明条件和应对";
    if (new Set(conditions).size !== conditions.length) return which + "请合并重复条件";
    if (levels.some((k) => s[k] != null && (!Number.isFinite(s[k]) || s[k]! <= 0 || s[k]! > 999999))) {
      return which + "价格需为有效正数";
    }
    if ((s.low == null) !== (s.high == null) || (s.low && s.high && s.low > s.high))
      return which + "请完整核对观察区间";
    if (s.stop && (s.low ?? s.target) && s.stop >= (s.low ?? s.target)!)
      return which + "防守价需低于下沿或目标价";
    if (s.target && s.high && s.target <= s.high) return which + "目标价需高于上沿";
  }
  return "";
}

export function planTime(value: string) {
  if (!Number.isFinite(Date.parse(value))) return "时间待核";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    hour12: false,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}
