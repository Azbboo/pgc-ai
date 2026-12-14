"use client";

import { useState } from "react";
import { ArrowRight, CheckCircle2, FlaskConical, X } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { StrategyEvolutionProposal } from "@/types/terminal";
import { safeNum } from "./strategyEvolutionUtils";

function MetricCompareRow({
  label,
  oldVal,
  newVal,
  delta,
  formatVal,
  formatDelta,
  lowerIsBetter = false,
}: {
  label: string;
  oldVal: number;
  newVal: number;
  delta: number;
  formatVal: (v: number) => string;
  formatDelta: (d: number) => string;
  lowerIsBetter?: boolean;
}) {
  const improved = lowerIsBetter ? delta <= 0 : delta >= 0;
  return (
    <div className="font-mono-num tabular-nums flex items-center justify-between gap-2 rounded bg-app/70 px-2.5 py-1.5 text-[10.5px]">
      <span className="font-sans text-ink2">{label}</span>
      <div className="flex items-center gap-1.5">
        <span className="text-ink2/80">{formatVal(oldVal)}</span>
        <ArrowRight className="h-2.5 w-2.5 text-ink2/60" />
        <span className="font-bold text-ink1">{formatVal(newVal)}</span>
        <span
          className={`min-w-[46px] rounded px-1 py-0.5 text-right text-[9.5px] font-bold ${
            improved ? "bg-up/15 text-up" : "bg-down/15 text-down"
          }`}
        >
          {formatDelta(delta)}
        </span>
      </div>
    </div>
  );
}

export function EvolutionProposalCard({
  prop,
  isAdmin,
  busy,
  onProposalAction,
}: {
  prop: StrategyEvolutionProposal;
  isAdmin: boolean;
  busy: boolean;
  onProposalAction: (proposalId: string, action: "adopt" | "shadow" | "dismiss") => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const bm = prop.baseline_metrics;
  const pm = prop.proposed_metrics;
  const dWin = safeNum(pm.win_rate) - safeNum(bm.win_rate);
  const dAvg = safeNum(pm.avg_close_pct) - safeNum(bm.avg_close_pct);
  const dNoodle = safeNum(pm.big_noodle_rate) - safeNum(bm.big_noodle_rate);
  const dEq = safeNum(pm.portfolio_return_pct) - safeNum(bm.portfolio_return_pct);
  const comparable =
    bm.verified_picks > 0 &&
    pm.verified_picks > 0 &&
    [bm, pm].every((m) =>
      [m.win_rate, m.avg_close_pct, m.big_noodle_rate, m.portfolio_return_pct].every(Number.isFinite)
    );
  const oosNew = pm.oos_metrics;
  const oosOld = bm.oos_metrics;
  const dOosAvg =
    oosNew &&
    oosOld &&
    oosOld.verified_picks > 0 &&
    oosNew.verified_picks > 0 &&
    Number.isFinite(oosNew.avg_close_pct) &&
    Number.isFinite(oosOld.avg_close_pct)
      ? safeNum(oosNew.avg_close_pct) - safeNum(oosOld.avg_close_pct)
      : null;
  const baseTag = prop.base_version_id.split("@")[1]?.slice(0, 6) || "v1.0";
  const hasLongDiagnosis = (prop.diagnosis_text?.length ?? 0) > 90;
  const winTraits = prop.attribution?.win_traits ?? [];
  const lossTraits = prop.attribution?.loss_traits ?? [];

  return (
    <article className="rounded-lg border border-gold/35 bg-panel p-3">
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-12">
        <div className="flex min-w-0 flex-col justify-between xl:col-span-7">
          <div>
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-bold text-gold">
                  {prop.strategy_name}
                </span>
                <span className="font-mono-num tabular-nums flex items-center gap-1 text-[10.5px] text-optic">
                  <span>{baseTag}</span>
                  <ArrowRight className="h-3 w-3" />
                  <b>{prop.proposed_version_tag}</b>
                </span>
                <span className="font-mono-num tabular-nums text-[10px] text-ink2">{prop.trade_date}</span>
              </div>
              <span className="rounded bg-subtle px-1.5 py-0.5 text-[9.5px] text-ink2">
                {prop.engine_mode}
              </span>
            </div>

            <h3 className="mt-1.5 text-xs font-bold text-ink1">{prop.title}</h3>

            <div className="mt-2 space-y-1 rounded-md border border-hairline bg-rail/80 p-2 text-[10.5px]">
              <div className="text-[10px] font-semibold text-ink2">规则变动对照</div>
              {prop.diff_items.map((df, i) => (
                <div key={i} className="flex flex-wrap items-center gap-1.5">
                  <span className="font-medium text-ink1">{df.field}：</span>
                  <span className="font-mono-num tabular-nums text-ink2 line-through opacity-70">{df.old}</span>
                  <ArrowRight className="h-2.5 w-2.5 text-gold" />
                  <span className="font-mono-num tabular-nums font-semibold text-gold">{df.new}</span>
                </div>
              ))}
            </div>

            <p
              className={`mt-2 whitespace-pre-line text-[11px] leading-relaxed text-ink2 ${
                expanded ? "" : "line-clamp-2"
              }`}
            >
              {prop.diagnosis_text}
            </p>

            {(hasLongDiagnosis || winTraits.length > 0 || lossTraits.length > 0) && (
              <button
                type="button"
                onClick={() => setExpanded((v) => !v)}
                className="mt-1 inline-flex items-center gap-0.5 text-[10.5px] font-medium text-optic hover:underline"
              >
                {expanded ? "收起归因详情" : "展开完整归因"}
              </button>
            )}

            {expanded && (winTraits.length > 0 || lossTraits.length > 0) && (
              <div className="mt-2 flex flex-wrap gap-1.5 text-[10px]">
                {winTraits.slice(0, 3).map((t, i) => (
                  <span key={`w-${i}`} className="rounded bg-up/10 px-1.5 py-0.5 text-up">
                    盈利特征 · {t}
                  </span>
                ))}
                {lossTraits.slice(0, 3).map((t, i) => (
                  <span key={`l-${i}`} className="rounded bg-down/10 px-1.5 py-0.5 text-down">
                    亏损特征 · {t}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="flex flex-col justify-between rounded-md border border-hairline bg-rail/60 p-2.5 xl:col-span-5">
          <div>
            <div className="mb-1.5 flex items-center justify-between text-[10px] text-ink2">
              <span className="font-semibold text-ink1">调整前后历史对照</span>
              <span className="font-mono-num tabular-nums">
                样本 {bm.verified_picks ?? "—"} → {pm.verified_picks ?? "—"} 笔
              </span>
            </div>
            {comparable ? (
              <div className="space-y-1.5">
                <MetricCompareRow
                  label="次日胜率"
                  oldVal={safeNum(bm.win_rate)}
                  newVal={safeNum(pm.win_rate)}
                  delta={dWin}
                  formatVal={(v) => `${v.toFixed(1)}%`}
                  formatDelta={(d) => `${d >= 0 ? "+" : ""}${d.toFixed(1)}%`}
                />
                <MetricCompareRow
                  label="次日均益"
                  oldVal={safeNum(bm.avg_close_pct)}
                  newVal={safeNum(pm.avg_close_pct)}
                  delta={dAvg}
                  formatVal={(v) => fmtPct(v)}
                  formatDelta={(d) => `${d >= 0 ? "+" : ""}${d.toFixed(2)}%`}
                />
                <MetricCompareRow
                  label="大面率"
                  oldVal={safeNum(bm.big_noodle_rate)}
                  newVal={safeNum(pm.big_noodle_rate)}
                  delta={dNoodle}
                  lowerIsBetter
                  formatVal={(v) => `${v.toFixed(1)}%`}
                  formatDelta={(d) => `${d >= 0 ? "+" : ""}${d.toFixed(1)}%`}
                />
                <MetricCompareRow
                  label="模拟仓收益"
                  oldVal={safeNum(bm.portfolio_return_pct)}
                  newVal={safeNum(pm.portfolio_return_pct)}
                  delta={dEq}
                  formatVal={(v) => fmtPct(v)}
                  formatDelta={(d) => `${d >= 0 ? "+" : ""}${d.toFixed(1)}%`}
                />
              </div>
            ) : (
              <div className="py-2 text-ink2">缺少同口径已验证样本</div>
            )}

            {oosNew && oosNew.verified_picks > 0 && (
              <div className="mt-2 rounded border border-optic/30 bg-optic/10 px-2 py-1.5 text-[10px]">
                <div className="flex flex-wrap items-center justify-between gap-1">
                  <span className="font-semibold text-optic">
                    样本外结果（后 30% · {oosNew.verified_picks}笔）
                  </span>
                  {pm.split_date && (
                    <span className="font-mono-num tabular-nums text-[9.5px] text-ink2">切分 {pm.split_date}</span>
                  )}
                </div>
                <div className="font-mono-num tabular-nums mt-0.5 flex flex-wrap items-center gap-x-2 text-ink1">
                  <span>胜率 {fmtPct(oosNew.win_rate, 1, false)}</span>
                  <span>均益 {fmtPct(oosNew.avg_close_pct)}</span>
                  {dOosAvg !== null && (
                    <span className={dOosAvg >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                      ({dOosAvg >= 0 ? "+" : ""}
                      {dOosAvg.toFixed(2)}%)
                    </span>
                  )}
                  <span>大面 {fmtPct(oosNew.big_noodle_rate, 1, false)}</span>
                </div>
              </div>
            )}
          </div>

          {isAdmin && (
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-1.5 border-t border-hairline pt-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onProposalAction(prop.proposal_id, "adopt")}
                  className="flex items-center gap-1 rounded bg-up px-2.5 py-1 text-[10.5px] font-bold text-white hover:opacity-90 disabled:opacity-40"
                >
                  <CheckCircle2 className="h-3 w-3" />
                  预览采纳
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onProposalAction(prop.proposal_id, "shadow")}
                  className="flex items-center gap-1 rounded border border-purpleWarn/50 bg-purpleWarn/15 px-2 py-1 text-[10.5px] font-semibold text-purpleWarn hover:bg-purpleWarn hover:text-[var(--control-ink)] disabled:opacity-40"
                >
                  <FlaskConical className="h-3 w-3" />
                  影子跟测
                </button>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() => onProposalAction(prop.proposal_id, "dismiss")}
                className="flex items-center gap-0.5 rounded px-2 py-1 text-[10.5px] text-ink2 hover:bg-subtle hover:text-ink1"
              >
                <X className="h-3 w-3" />
                忽略
              </button>
            </div>
          )}
        </div>
      </div>
    </article>
  );
}
