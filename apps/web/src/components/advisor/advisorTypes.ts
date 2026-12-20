import type { ChanChartAnchorItem, ChanMeta } from "@/lib/chanApi";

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
  client_request_id?: string;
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
  chartAnchors?: ChanChartAnchorItem[];
  chanMeta?: ChanMeta;
  modelProfileId?: string;
  modelLabel?: string;
  fallbackUsed?: boolean;
  fallbackFromLabel?: string;
  fallbackReasonCn?: string;
  fallbackNotice?: string;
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

const chanTerms: Record<string, string> = {
  ZG: "中枢上沿", ZD: "中枢下沿", GG: "中枢高点", DD: "中枢低点",
  PIVOT: "中枢", STROKE: "笔", FRACTAL: "分型", QFQ: "前复权", MACD_AREA: "柱面积",
  BUY1: "一买", BUY2: "二买", BUY3: "三买", SELL1: "一卖", SELL2: "二卖", SELL3: "三卖",
  LATEST_PIVOT: "最近中枢", LATEST_SIGNAL: "最近买卖点", LATEST_DIVERGENCE: "最近背驰",
  OVERLAY_SUMMARY_CN: "缠论结构", WATCH_NOTE_CN: "观察提示", INVALIDATION_PRICE: "失效位",
  AREA_SHRINK_PCT: "柱面积萎缩比例", PIVOT_ID: "对应中枢", SIGNAL_ID: "对应买卖点",
  START_STROKE: "起始笔", END_STROKE: "结束笔", MACD_AREA_1: "前笔柱面积", MACD_AREA_2: "本笔柱面积",
  START_DATE: "起始日", END_DATE: "结束日", ANCHOR_DATE: "锚定日", CONFIRMED_DATE: "确认日",
  IS_CONFIRMED: "是否确认", IS_EXTENDING: "是否延伸", ADJUST_MODE: "复权方式", ADJ_APPLIED: "是否复权",
  REASON_CN: "判定理由", INVALIDATION_CN: "失效条件", DIVERGENCE_PAIR_ID: "对应背驰",
};
const chanWord = new RegExp("\\b(" + Object.keys(chanTerms).join("|") + ")(?![a-z_])", "gi");

export function readable(value: unknown): string {
  if (typeof value !== "string") return "";
  return value
    .replace(/\b(?:NaN|undefined|Infinity|null)\b|\[object Object\]/gi, "待核")
    .replace(
      /\b(?:DuckDB|Redis|PostgreSQL|FastAPI|WebSocket|MeoZ|Tavily|Bocha|OPRA|Polygon|Massive|API|JSON)\b/gi,
      "资料"
    )
    .replace(/ARB_0[1-5][A-Z_]*|Layer-1/gi, "风控纪律")
    .replace(/\bRolling\s*20D\b/gi, "近20日滚动")
    .replace(/\bStage\s*3\b/gi, "第三阶段")
    .replace(/\bLIVE\b/gi, "盘中实时")
    .replace(/\bSLOT\b/gi, "席位")
    .replace(/\bD3\b/gi, "图表")
    .replace(/\bTreemap\b/gi, "热力图")
    .replace(/\bJWT\b/gi, "登录凭证")
    .replace(/\bIGNITE\b/gi, "点火")
    .replace(/\bBLEED\b/gi, "回落")
    .replace(/\bLAGGARD\b/gi, "补涨")
    // “工程”也可能是证券简称或行业的一部分，只改明确的技术用语和独立词。
    .replace(
      /(?:软件|前端|后端|系统|数据|算法|研发|开发|代码|测试|部署|模型|平台|服务|底层|技术|架构)工程(师|化)?/g,
      (_, suffix) => (suffix === "师" ? "技术人员" : suffix === "化" ? "技术应用" : "技术方案")
    )
    .replace(/工程师/g, "技术人员")
    .replace(/工程化/g, "实际应用")
    // “海油工程代码为…”和“航天工程实现…”也能匹配右侧词语，需要同时检查左侧词界。
    .replace(
      /工程(?=实现|架构|调试|链路|参数|视角|细节|层面|约束|代码|依赖|部署|接口|模块|能力|团队|研发|开发|优化|改造|重构|规范|门禁|质量|交付|落地|实践|验证)/g,
      (word, offset, text) => {
        const left = text.slice(Math.max(0, offset - 2), offset);
        return /(?:^|[^\u4e00-\u9fff]|[从按在的与和是及由对到]|涉及|讨论|检查|分析|关注|核对)$/.test(left)
          ? "技术"
          : word;
      }
    )
    .replace(/(?<![\u4e00-\u9fff])工程(?![\u4e00-\u9fff])/g, "方案")
    .replace(chanWord, word => chanTerms[word.toUpperCase()])
    .replace(/VWAP/gi, "分时均价")
    .replace(/VBP/gi, "筹码分布")
    .replace(/VCP/gi, "紧致平台")
    .replace(/SOP/gi, "操作纪律");
}

// Existing installations may still have the original preset labels.
const legacyLabels = new Map([
  ["DeepSeek", "极速问答"], ["通义千问", "通用研判"], ["智谱", "深度推演"], ["Kimi", "长文复盘"],
  ["Anthropic 官方", "深度会诊"], ["Google Gemini", "多模态分析"], ["本地服务", "本地模型"],
]);

export function displayModelLabel(label: string): string {
  return legacyLabels.get(label) ?? readable(label);
}

export function sanitizeModelNotice(text: string): string {
  return readable(text).replace(/「([^「」]+)」/g, (_, label: string) => `「${displayModelLabel(label)}」`);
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
    case "chart_anchors":
    case "done":
    case "meta": {
      const patch: AdvisorThoughtState = {};
      const meta = data.chan_meta as Record<string, unknown> | null;
      if (meta && typeof meta.symbol === "string" && /^\d{6}\.(SH|SZ|BJ)$/.test(meta.symbol) &&
          (meta.period === "day" || meta.period === "week" || meta.period === "month") &&
          (meta.adjust_mode === "qfq" || meta.adjust_mode === "none")) {
        patch.chanMeta = { symbol: meta.symbol, period: meta.period, adjustMode: meta.adjust_mode,
          adjApplied: typeof meta.adj_applied === "boolean" ? meta.adj_applied : undefined, summaryCn: readable(meta.summary_cn) };
        if (Array.isArray(data.chart_anchors)) patch.chartAnchors = data.chart_anchors.filter(a =>
          a && ["pivot", "signal", "stroke"].includes(a.kind) && typeof a.label_cn === "string" &&
          typeof a.start_date === "string" && typeof a.end_date === "string" &&
          Number.isFinite(a.price_low) && Number.isFinite(a.price_high) && a.price_high >= a.price_low && a.price_low > 0
        ).slice(0, 4);
      }
      if (typeof data.profile_id === "string") patch.modelProfileId = data.profile_id;
      if (typeof data.model_label === "string") patch.modelLabel = displayModelLabel(data.model_label);
      if (typeof data.fallback_used === "boolean") patch.fallbackUsed = data.fallback_used;
      if (typeof data.fallback_from_label === "string") patch.fallbackFromLabel = displayModelLabel(data.fallback_from_label);
      if (typeof data.fallback_reason_cn === "string") patch.fallbackReasonCn = readable(data.fallback_reason_cn);
      if (typeof data.fallback_notice === "string") patch.fallbackNotice = sanitizeModelNotice(data.fallback_notice);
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
