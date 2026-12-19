export const lenses = {
  balanced: ["实战综合", "综合催化、量价、资金与赔率"],
  leader_relay: ["龙头接力", "看连板梯队、竞价尾段与游资承接"],
  trend_chan: ["趋势缠论", "查中枢、平台突破和缩量回踩"],
  strict_risk: ["严格风控", "先查异动、业绩和资金陷阱"],
} as const;
export type AdvisorLens = keyof typeof lenses;
export type AdvisorToolStep = { tool: string; label: string; ok: boolean };
export type AdvisorSourceCitation = { title: string; source_label: string; published_at: string; snippet: string };
export type AdvisorDebateView = { role: "bull" | "bear"; source: "llm"; text: string };
export type AdvisorVerdict = { stance: string; trigger: string; invalidation_rule: string; counter: string };
export type AdvisorPrivateBadge =
  | "actual"
  | "paper"
  | "plan"
  | "risk_slots"
  | "rules"
  | "notes"
  | "memories"
  | "lessons";
export type AdvisorMemoryPrompt = {
  title: string;
  lesson_text: string;
  lesson_type: "PREFERENCE" | "MISTAKE" | "PLAYBOOK_WIN";
  emotion_stage?: string;
  pattern_tag?: string;
  weight?: number;
};
export type AdvisorActionCard = { symbol: string; name: string; note?: string } & (
  | { type: "add_plan"; strike_low: number; strike_high: number; stop_price: number; target_price: number }
  | { type: "tactical_band"; low: number; high: number; stop: number; target: number }
  | {
      type: "monitor_rule";
      rule_type: "PRICE_BELOW" | "PRICE_ABOVE" | "STOP_LOSS" | "PCT_SURGE" | "VOL_SPIKE";
      threshold: number;
      stop_price?: number;
    }
  | { type: "research_thesis"; title: string; thesis: string; counter: string; evidence: string }
);
export type AdvisorDegradedInfo = {
  reason_code: string;
  reason_cn: string;
  retryable: boolean;
  facts_snapshot: Record<string, unknown>;
};
export interface AdvisorThoughtState {
  question?: string;
  sessionId?: string;
  lens?: AdvisorLens;
  deepConsult?: boolean;
  allowNewBuy?: boolean;
  statusLabel?: string;
  thought?: string;
  toolSteps?: AdvisorToolStep[];
  sources?: AdvisorSourceCitation[];
  debateViews?: AdvisorDebateView[];
  verdict?: AdvisorVerdict;
  actionCards?: AdvisorActionCard[];
  memoryPrompts?: AdvisorMemoryPrompt[];
  privateBadges?: AdvisorPrivateBadge[];
  degraded?: AdvisorDegradedInfo;
}

export function readable(value: unknown): string {
  if (typeof value !== "string") return "";
  return value
    .replace(/\b(?:NaN|undefined|Infinity|null)\b|\[object Object\]/gi, "待核")
    .replace(
      /\b(?:DuckDB|Redis|PostgreSQL|FastAPI|WebSocket|MeoZ|Tavily|Bocha|OPRA|Polygon|Massive|API|JSON)\b/gi,
      "资料"
    )
    .replace(/ARB_0[1-5][A-Z_]*|Layer-1/gi, "风控纪律")
    .replace(/VWAP/gi, "分时均价")
    .replace(/VBP/gi, "筹码分布")
    .replace(/VCP/gi, "紧致平台")
    .replace(/SOP/gi, "操作纪律");
}

export function advisorPatch(
  prev: AdvisorThoughtState,
  event: string,
  data: Record<string, unknown>
): AdvisorThoughtState {
  const row = data as unknown as AdvisorToolStep;
  switch (event) {
    case "status":
    case "heartbeat":
      return { statusLabel: readable(data.label) };
    case "thought":
      return { thought: ((prev.thought ?? "") + readable(data.text)).slice(0, 2400) };
    case "tool_step":
      return { toolSteps: [...(prev.toolSteps ?? []), row] };
    case "debate_view":
      return { debateViews: [...(prev.debateViews ?? []), data as unknown as AdvisorDebateView] };
    case "action_card":
      return { actionCards: [...(prev.actionCards ?? []), data as AdvisorActionCard] };
    case "memory_prompt":
      return { memoryPrompts: [data as AdvisorMemoryPrompt] };
    case "degraded":
      return {
        degraded: data as AdvisorDegradedInfo,
        actionCards: [],
        memoryPrompts: [],
        debateViews: [],
        thought: "",
      };
    case "done":
    case "meta": {
      const patch: AdvisorThoughtState = {};
      if (typeof data.allow_new_buy === "boolean") patch.allowNewBuy = data.allow_new_buy;
      if (typeof data.session_id === "string") patch.sessionId = data.session_id;
      if (Array.isArray(data.private_context_loaded)) patch.privateBadges = data.private_context_loaded;
      if (Array.isArray(data.sources)) patch.sources = data.sources;
      if (Array.isArray(data.tool_steps)) patch.toolSteps = data.tool_steps;
      if (Array.isArray(data.debate_views)) patch.debateViews = data.debate_views;
      if (Array.isArray(data.action_cards)) patch.actionCards = data.action_cards;
      if (data.memory_prompt) patch.memoryPrompts = [data.memory_prompt as AdvisorMemoryPrompt];
      if (data.verdict_card) patch.verdict = data.verdict_card as AdvisorVerdict;
      if (data.degraded_info) patch.degraded = data.degraded_info as AdvisorDegradedInfo;
      if (typeof data.thought === "string") patch.thought = readable(data.thought);
      return patch;
    }
    default:
      return {};
  }
}
