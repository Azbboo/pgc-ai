import { marketLabel } from "@/lib/crossMarketApi";
import { safeNum } from "@/lib/formatters";
import type { AgentPickItem } from "@/types/tradingAgent";

export const setups = [
  {
    key: "TREND_BREAKOUT", label: "趋势首动",
    badgeClass: "border-optic/35 bg-optic/10 text-optic",
    reason: "观察趋势延续与回踩时的量价承接",
  },
  {
    key: "PULLBACK_DIP", label: "分歧低吸",
    badgeClass: "border-gold/40 bg-gold/10 text-gold",
    reason: "观察强势股分歧后能否守住短期均线",
  },
  {
    key: "BOARD_RELAY", label: "前排接力",
    badgeClass: "border-up/35 bg-up/10 text-up",
    reason: "前排接力只观察分歧转强，避免追高",
  },
  {
    key: "EARLY_LURK", label: "初动潜伏",
    badgeClass: "border-purpleWarn/45 bg-purpleWarn/15 text-ink1",
    reason: "细分方向初动，观察回踩五日线承接与十日线支撑",
  },
  {
    key: "WAVE2_REIGNITE", label: "二波重启",
    badgeClass: "border-gold/45 bg-gold/15 text-ink1",
    reason: "回调降温后再度转强，观察承接能否持续",
  },
] as const;

export type SetupFilter = "ALL" | (typeof setups)[number]["key"];

// Match the dated evidence in pick_ranking.infer_setup_type for older snapshots.
function legacySetup(pick: AgentPickItem) {
  const facts = pick.quant_facts ?? {};
  const limit = /^(43|83|87|92)/.test(pick.symbol) ? 29.5 : /^(300|301|688)/.test(pick.symbol) ? 19.5 : 9.7;
  const pct = safeNum(facts.pct_chg, NaN);
  if (safeNum(facts.boards) >= 1 || (pct >= limit && !/ST/i.test(pick.name))) return setups[2];
  if (safeNum(facts.turnover_yi) >= 1) {
    if (facts.latent_wave === "WAVE2") return setups[4];
    if (facts.latent_wave === "WAVE1") return setups[3];
  }
  const ma = safeNum(facts.ma10);
  const support = Math.max(safeNum(facts.ma5), ma);
  if (facts.early_ignition_subtheme && facts.ret_5d != null && safeNum(facts.ret_5d, Infinity) <= 15 &&
      safeNum(facts.turnover_yi) >= 1.0 && support > 0 && safeNum(facts.price) >= support &&
      (facts.strategy_cluster || facts.us_confirmation || facts.positive_catalyst)) return setups[3];
  if (facts.had_recent_zt_5d === true || facts.pullback_candidate === true ||
      (safeNum(facts.ret_5d) >= 6 && pct >= -4.5 && pct <= 3.5 && ma > 0 && safeNum(facts.price) >= ma * 0.98)) {
    return setups[1];
  }
  return setups[0];
}

// Phase 1 keeps a three-way fallback in setup_type alongside the persisted early decision.
function earlyDecision(pick: AgentPickItem) {
  if (pick.early_setup_type === "WAVE2_REIGNITE" || pick.quant_facts?.early_setup_type === "WAVE2_REIGNITE"
      || pick.early_setup_label === "二波重启" || pick.quant_facts?.early_setup_label === "二波重启") return setups[4];
  return pick.early_setup_type === "EARLY_LURK" || pick.quant_facts?.early_setup_type === "EARLY_LURK"
    || pick.early_setup_label === "初动潜伏" || pick.quant_facts?.early_setup_label === "初动潜伏" ? setups[3] : undefined;
}

function setupFor(pick: AgentPickItem) {
  return earlyDecision(pick) ?? setups.find((s) => s.key === pick.setup_type)
    ?? setups.find((s) => s.key === pick.quant_facts?.setup_type)
    ?? setups.find((s) => s.label === pick.setup_label)
    ?? legacySetup(pick);
}

export function pickSetup(pick: AgentPickItem) {
  const setup = setupFor(pick);
  if (earlyDecision(pick) && pick.setup_type !== setup.key) {
    const reason = marketLabel(pick.quant_facts?.latent_reason);
    return reason ? { ...setup, reason } : setup;
  }
  const reason = [pick.setup_reason, pick.quant_facts?.setup_reason].find(
    (value): value is string => typeof value === "string" && !!marketLabel(value) && /[\u4e00-\u9fff]/.test(value)
      && !/SUB:|\b(?:API|CORS|Proxy|JSON|SWR|Cache|[A-Z]+_[A-Z_]+)\b/i.test(value)
  );
  return { ...setup, reason: reason?.trim() || setup.reason };
}

export function filterSetups(picks: AgentPickItem[], key: SetupFilter) {
  return key === "ALL" ? picks : picks.filter((p) => setupFor(p).key === key);
}
