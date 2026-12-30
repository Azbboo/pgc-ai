import type { ResearchPoolItem, StrategyArenaSelectionId, StrategyTrackKey } from "@/types/screener";
import type { AgentStyleMode } from "@/types/tradingAgent";

const strategyLabels = {
  short_mainline: "短线主线",
  trend_leader: "趋势中军",
  event_lurk: "事件潜伏",
  short_term: "短线",
  trend_rotation: "趋势轮动",
  opportunities: "全部机会",
  resonance: "策略共振",
  vol_breakout: "温和放量启动",
  first_board: "首板精选",
  first_board_pullback: "首板后缩量调整",
  mainline_leader_dip: "主线中军趋势回踩",
  weak_to_strong: "分歧弱转强",
  hotmoney_resonance: "游资共振",
  broken_board_rebound: "断板红开反包",
  r08_weak_to_strong: "主线分歧弱转强",
  auction_hunter: "竞价抢筹",
  r03_leader_relay: "主线龙头温和接力",
  r09_anti_nuke: "断板低开防核反抽",
  sector_resonance_trend: "板块共振趋势启动",
  inst_vcp_breakout: "机构缩量收敛突破",
  chan_structure_buy: "缠论中枢二三买",
  breakout_pullback_vcp: "真突破缩量回踩",
  trend_core_dip_v2: "趋势中军均线低吸",
  consumer_dividend_rotation: "消费红利轮动",
} satisfies Record<StrategyArenaSelectionId | AgentStyleMode | Lowercase<StrategyTrackKey>, string>;

const labels = new Map(Object.entries({
  ...strategyLabels,
  v6_steady: "竞价稳健",
  auction_hunter: "竞价精选",
  watching: "观察", triggered: "触发", holding: "持仓", exited: "已了结", eliminated: "已淘汰",
  watch: "观察", ready: "待买", executed: "已成交", audited: "已验真",
  ai_pending: "待核对", ai_archived: "已归档", pending: "待核对", avoid: "回避",
  next_open: "次日开盘买点", auction_open: "竞价买点", unbuyable: "一字涨停未成交",
  right_dip: "右侧低吸", breakout_retest: "突破回踩", auc_confirm: "竞价确认",
  screener: "选股雷达", manual: "手动添加", trading_agent: "情报研判", agent: "情报研判",
}));

const legacyPatternLabels: ReadonlyArray<readonly [RegExp, string]> = [
  [/竞价猎手抢筹/g, "竞价精选"],
  [/竞价猎手/g, "竞价精选"],
];

// Translate embedded strategy codes without changing prices, stock codes or the rest of a rationale.
export function formatPoolText(raw?: string | null) {
  return (raw ?? "").replace(/[a-zA-Z][a-zA-Z0-9_]+/g, (word) =>
    labels.get(word.toLowerCase()) ?? (word.includes("_") ? "待核对" : word)
  );
}

export function formatPoolPatternLabel(raw?: string | null) {
  // Only a whole lowercase label is an unknown identifier. Keep AI精选, MA10 and 20cm intact.
  const mapped = legacyPatternLabels.reduce(
    (text, [pattern, next]) => text.replace(pattern, next),
    formatPoolText(raw)
  );
  return mapped.split("·")
    .map((s) => s.trim().replace(/^[a-z][a-z0-9]*$/, "待核对"))
    .filter(Boolean).join(" · ");
}

export function poolGrade(item: ResearchPoolItem) {
  const grades = { S: "重点", A: "关注", B: "观察", PENDING: "待核对", AVOID: "回避" };
  return grades[item.ai_grade] ?? "待核对";
}

export function poolStage(stage?: string) {
  return labels.get((stage || "WATCHING").toLowerCase()) ?? "待核对";
}
