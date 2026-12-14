import type { ApiPreparationItem, ApiPreparationRef } from "@pgc-ai/api-contract";
import { horizonLabel, levelLabel, levels, proposal, type Terms } from "./planModel";
import type { Plan } from "./journal";

export type PreparationNote = Pick<ApiPreparationItem, "facts" | "question" | "omitted"> & {
  as_of: string;
  since: string;
  target: string;
};
export type PreparationSeed = PreparationNote & ApiPreparationRef;

export function matchPlans(item: ApiPreparationItem, plans: Plan[]) {
  return item.links.map((link) =>
    plans.find(
      (p) =>
        p.symbol === item.symbol &&
        p.id === link.id &&
        p.version === link.version &&
        (p.book?.revision ?? null) === link.revision
    )
  );
}

/** A local suggestion. Copy the chosen scenario and never change its levels or response. */
export function fromPreparation(item: ApiPreparationItem, target: string, plan?: Plan): Terms {
  const base = proposal(item.symbol, plan);
  const selected = base.scenarios[base.primary];
  const conditions = selected.conditions.filter((s) => s.trim());
  const condition = target + " 核对 · " + item.question;
  if (conditions.length < 6 && !conditions.includes(condition)) conditions.push(condition);
  const evidence =
    item.facts.find((f) => f.risk || ["discovery", "note", "alert", "holding"].includes(f.kind)) ??
    item.facts.find((f) => f.kind === "close" && !item.missing);
  const subject = evidence ? [evidence.day, evidence.text].filter(Boolean).join(" ") : item.name;
  return {
    ...base,
    goal: base.goal || subject + "。待核实 · " + item.question,
    invalidation: base.invalidation || "若原始材料与判断相反，或无法核实关键依据，暂停采用本预案。",
    scenarios: base.scenarios.map((s, index) =>
      index !== base.primary
        ? s
        : {
            ...s,
            conditions,
            response: s.response || "先核对来源和价格变化，记录与预期不符的地方。",
          }
    ),
  };
}

export type PlanDiff = { label: string; before: string; after: string };

export function changesBetween(earlier: Terms, later: Terms) {
  const changes: PlanDiff[] = [];
  function compare(label: string, a?: string | number | null, b?: string | number | null) {
    const before = String(a ?? "").trim();
    const after = String(b ?? "").trim();
    if (before !== after) changes.push({ label, before, after });
  }
  compare("计划依据", earlier.goal, later.goal);
  compare("失效条件", earlier.invalidation, later.invalidation);
  compare("周期", horizonLabel[earlier.horizon ?? "general"], horizonLabel[later.horizon ?? "general"]);
  compare("跟踪情景", earlier.scenarios[earlier.primary]?.label, later.scenarios[later.primary]?.label);
  for (let index = 0; index < Math.max(earlier.scenarios.length, later.scenarios.length); index++) {
    const a = earlier.scenarios[index],
      b = later.scenarios[index];
    const which = "情景 " + (index + 1) + " · ";
    compare(which + "名称", a?.label, b?.label);
    compare(which + "核验条件", a?.conditions.join("\n"), b?.conditions.join("\n"));
    compare(which + "应对", a?.response, b?.response);
    for (const k of levels) compare(which + levelLabel[k], a?.[k], b?.[k]);
  }
  return changes;
}

export type Report = import("@pgc-ai/api-contract").ApiPlanReport;
export const labelFor = (r: Report) => (r.kind === "model" ? "模型解读" : "规则核验");

function shorten(value: string, max: number) {
  const words = value.trim();
  return words.length > max ? words.slice(0, max - 1) + "…" : words;
}

/** Apply only text from the selected report. Explicitly preserve all prior levels and terms. */
export function fromReport(base: Terms, r: Report): Terms {
  if (r.symbol !== base.symbol) return base;
  const selected = base.scenarios[base.primary];
  const extra = "待核 · " + labelFor(r) + "第 " + r.revision + " 版　" + r.conclusion;
  const room = 500 - base.goal.length - 1;
  const goal = !base.goal.trim()
    ? shorten(extra, 500)
    : room >= 36 && !base.goal.includes(extra)
      ? base.goal + "\n" + shorten(extra, room)
      : base.goal;
  const conditions = selected.conditions.filter((value) => value.trim());
  for (const note of [r.caution && "复查反证 · " + r.caution, r.gap && "核实缺口 · " + r.gap]) {
    const check = shorten(note, 120);
    if (check && conditions.length < 6 && !conditions.includes(check)) conditions.push(check);
  }
  if (!conditions.length) conditions.push(shorten("核实 · " + r.question, 120));
  return {
    ...base,
    goal,
    invalidation:
      base.invalidation ||
      (r.caution
        ? "若下述反证经核实且推翻原判断，暂停采用预案。\n" + r.caution
        : "若原始资料推翻研究结论，暂停采用预案。"),
    scenarios: base.scenarios.map((s, i) =>
      i !== base.primary
        ? s
        : {
            ...s,
            conditions,
            response: s.response || "逐条核实原始材料并记下判断变化。",
          }
    ),
  };
}
