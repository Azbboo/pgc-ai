import type { ApiMarketRegime, ApiStrategyPortfolioSummary } from "@pgc-ai/api-contract";
import { InfoTip } from "@/components/shared/InfoTip";
import type { StrategyArenaPickItem, StrategyArenaSelectionId } from "@/types/screener";

const labels = {
  low_atr_14: "波动稳健",
  dna_score: "股性质量",
  raw_score: "策略原分",
  mf_pct_board: "资金承接",
  etf_inflow_3d5d: "行业资金",
  lhb_real: "席位验证",
  s56_us: "细分主线与隔夜联动",
};

function scoreTip(grade: string, factors: Record<string, unknown>) {
  const value = factors?.percentile_score;
  if (typeof value !== "number" || !Number.isFinite(value)) return "";
  const breakdown = factors.factor_breakdown as Record<string, { score?: number; missing?: boolean }> | undefined;
  const headline = `${grade}级 · 百分位分 ${value.toFixed(1)}${value >= 90 ? " · 同策略前 10%" : ""}`;
  const reason = typeof factors.s_veto_reason === "string" ? factors.s_veto_reason : "";
  const parts = Object.entries(labels).map(([key, label]) => {
    const item = breakdown?.[key];
    if (typeof item?.score !== "number" || !Number.isFinite(item.score)) return "";
    return `${label} ${Math.round(item.score)}${item.missing ? "（缺数按中性）" : ""}`;
  });
  return [headline, reason, "同策略按相同时点比较，前25个交易日占六成，当日占四成。当日不足四只时只看前者。", ...parts].filter(Boolean).join("\n");
}

type ScoreProps = Pick<StrategyArenaPickItem, "grade" | "score" | "factors"> & { className: string };

export function ScoreBadge({ grade, score, factors, className }: ScoreProps) {
  const tip = scoreTip(grade, factors);
  return (
    <span className="inline-flex shrink-0 items-center">
      <span className={className} title={tip || "策略分，按当前场景计分"}>
        {tip && grade + "级 "}{Number.isFinite(score) ? score.toFixed(0) + "分" : "—"}
      </span>
      {tip && <InfoTip label={grade + "级评分依据"} content={tip} />}
    </span>
  );
}

const tracks: Record<string, string> = {
  short_term: "短线爆发", trend_large: "大盘中军", trend_small: "中小盘成长", defensive: "防御红利",
};

export function BudgetReading({ selection, regime }: {
  selection: StrategyArenaSelectionId;
  regime?: ApiMarketRegime | null;
}) {
  const cap = regime?.gross_cap;
  if (!regime?.regime_label || cap == null || !Number.isFinite(cap)) return null;
  const track = regime.strategy_tracks?.[selection];
  const budgets = Object.entries(regime.track_weights ?? {})
    .filter(([name, value]) => tracks[name] && Number.isFinite(value))
    .sort((a, b) => b[1] - a[1]);
  const current = budgets.find(([name]) => name === track);
  const lead = budgets[0]?.[0];
  const focus = current ? `${tracks[current[0]]}上限 ${Math.round(current[1] * cap * 100)}%` :
    lead ? tracks[lead] + "优先" : "";
  return (
    <span className="font-mono-num inline-flex flex-wrap items-center gap-x-1 rounded-subtle bg-subtle px-2 py-1 text-[11px] tabular-nums">
      <strong className="text-ink1">{regime.regime_label}</strong>
      <span className="text-optic">建议总仓 {Math.round(cap * 100)}%</span>
      {focus && <span className="text-ink2">{focus}</span>}
    </span>
  );
}

function metric(n?: number, suffix = "%") {
  return n != null && Number.isFinite(n) ? n.toFixed(2) + suffix : "—";
}

export function PortfolioStrip({ active, shadow }: {
  active?: ApiStrategyPortfolioSummary | null;
  shadow?: ApiStrategyPortfolioSummary | null;
}) {
  if (!active || !Number.isFinite(active.total_return_pct)) return null;
  const digits = "font-mono-num tabular-nums font-semibold text-ink1";
  const coreCount = active.strategy_ids?.length;
  const totalCount = shadow?.strategy_ids?.length;
  const extraCount = coreCount && totalCount ? totalCount - coreCount : 0;
  return (
    <section className="pgc-surface flex flex-wrap items-center gap-x-4 gap-y-1 rounded-card border border-hairline px-3 py-2 text-xs text-ink2">
      <span className="inline-flex items-center font-semibold text-ink1">
        主战全局风控组合{coreCount ? `（${coreCount} 套）` : ""}
        <InfoTip label="组合回测口径" content={`主战策略共用十个持仓名额，同一只股票只占一个。按日计价，买卖各收千分之一点五。近十日回撤达到百分之六时，次日仓位上限减半，回撤收窄至百分之三时解除。影子组合另加${extraCount > 0 ? ` ${extraCount} 套` : ""}观察策略。`}/>
      </span>
      <span>收益 <b className={digits}>{metric(active.total_return_pct)}</b></span>
      <span>最大回撤 <b className={digits}>{metric(active.max_drawdown_pct)}</b></span>
      <span>夏普比率 <b className={digits}>{metric(active.sharpe, "")}</b></span>
      <span>日均仓位 <b className={digits}>{metric(active.avg_exposure_pct)}</b></span>
      {active.breaker_active != null && (
        <span className={active.breaker_active ? "text-gold" : "text-ink2"}>
          {active.breaker_active ? "半仓熔断中" : "未熔断"}
          {Number.isFinite(active.breaker_days) && <span className="font-mono-num tabular-nums"> · 累计 {active.breaker_days} 天</span>}
        </span>
      )}
      {shadow && Number.isFinite(shadow.total_return_pct) && (
        <span className="font-mono-num tabular-nums">影子观察{totalCount ? `（${totalCount} 套）` : ""} · 收益 {metric(shadow.total_return_pct)} · 回撤 {metric(shadow.max_drawdown_pct)}</span>
      )}
    </section>
  );
}
