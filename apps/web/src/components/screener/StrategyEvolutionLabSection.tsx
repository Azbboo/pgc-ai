"use client";

import {
  ArrowRight,
  CheckCircle2,
  FlaskConical,
  GitBranch,
  RotateCcw,
  Sparkles,
  X,
} from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { StrategyEvolutionPayload } from "@/types/terminal";

function pctTone(val: number | null | undefined) {
  if (val === null || val === undefined || !Number.isFinite(val)) return "text-ink2";
  if (val > 0) return "text-up";
  if (val < 0) return "text-down";
  return "text-ink1";
}

interface StrategyEvolutionLabSectionProps {
  evo: StrategyEvolutionPayload;
  isAdmin: boolean;
  showVersionTree: boolean;
  actingId: string | null;
  onToggleVersionTree: () => void;
  onProposalAction: (proposalId: string, action: "adopt" | "shadow" | "dismiss") => void;
  onRollback: (versionId: string) => void;
}

export function StrategyEvolutionLabSection({
  evo,
  isAdmin,
  showVersionTree,
  actingId,
  onToggleVersionTree,
  onProposalAction,
  onRollback,
}: StrategyEvolutionLabSectionProps) {
  const pendingProposals = (evo.proposals ?? []).filter((p) => p.status === "PROPOSED");
  const resolvedProposals = (evo.proposals ?? []).filter((p) => p.status !== "PROPOSED");

  return (
    <section className="panel-card p-3">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Sparkles className="h-4 w-4 text-gold" />
          <span className="font-bold text-ink1">
            AI 选股进化实验室（历史 A/B 实测提案 · 影子赛马 · 版本记录）
          </span>
          {pendingProposals.length > 0 && (
            <span className="font-mono-num rounded bg-up/15 px-1.5 py-0.5 text-[10px] font-bold text-up">
              {pendingProposals.length} 项待审提案
            </span>
          )}
          {!isAdmin && (
            <span className="rounded border border-hairline bg-subtle px-2 py-0.5 text-[10px] text-ink2">
              策略自进化调度与版本变更仅限管理员操作
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={onToggleVersionTree}
          className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] text-ink1 hover:border-optic"
        >
          <GitBranch className="h-3 w-3 text-optic" />
          {showVersionTree ? "收起版本进化树" : `查看策略版本进化树 (${evo.version_tree.length})`}
        </button>
      </div>

      {showVersionTree && (
        <div className="mb-3 rounded-lg border border-hairline bg-rail p-2.5">
          <div className="mb-1.5 text-[11px] font-bold text-ink1">
            {isAdmin ? "策略版本进化树（支持随时一键切换或回滚至任意历史版本）" : "策略版本进化树（当前生效与历史版本只读预览）"}
          </div>
          <div className="grid grid-cols-1 gap-1.5 md:grid-cols-2 xl:grid-cols-3">
            {evo.version_tree.map((v) => {
              const summ = v.summary as Record<string, number>;
              return (
                <div
                  key={v.version_id}
                  className="flex items-center justify-between gap-2 rounded border border-hairline bg-panel px-2.5 py-1.5 text-[10.5px]"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-bold text-ink1">{v.strategy_name}</span>
                      <span className="font-mono-num font-semibold text-optic">{v.version_tag}</span>
                      <span
                        className={`rounded px-1 py-0.5 text-[9px] font-bold ${
                          v.status === "ACTIVE"
                            ? "bg-up/15 text-up"
                            : v.status === "SHADOW"
                            ? "bg-purpleWarn/15 text-purpleWarn"
                            : "bg-subtle text-ink2"
                        }`}
                      >
                        {v.status === "ACTIVE" ? "当前生效" : v.status === "SHADOW" ? "影子跟测" : "已归档"}
                      </span>
                    </div>
                    <div className="mt-0.5 truncate text-[10px] text-ink2">{v.change_note}</div>
                    {Number.isFinite(summ?.portfolio_return_pct) && (
                      <div className="font-mono-num text-[9.5px] text-ink2">
                        模拟 {fmtPct(summ.portfolio_return_pct)} · 胜率 {Number(summ.win_rate ?? 0).toFixed(1)}%
                      </div>
                    )}
                  </div>
                  {isAdmin && v.status !== "ACTIVE" && (
                    <button
                      type="button"
                      disabled={actingId === v.version_id}
                      onClick={() => onRollback(v.version_id)}
                      className="flex shrink-0 items-center gap-0.5 rounded border border-optic/50 bg-optic/10 px-2 py-1 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                    >
                      <RotateCcw className="h-3 w-3" />
                      启用/回滚
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {pendingProposals.length === 0 ? (
        <div className="rounded-lg border border-dashed border-hairline bg-subtle/30 py-6 text-center text-[11px] text-ink2">
          {isAdmin
            ? "当前所有进化提案已处理完毕，可点击上方「立即同步验真与进化」重新扫描最新行情归因。"
            : "当前暂无待审核的策略进化提案。"}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-2.5 xl:grid-cols-2">
          {pendingProposals.map((prop) => {
            const bm = prop.baseline_metrics;
            const pm = prop.proposed_metrics;
            const dWin = pm.win_rate - bm.win_rate;
            const dAvg = pm.avg_close_pct - bm.avg_close_pct;
            const dNoodle = pm.big_noodle_rate - bm.big_noodle_rate;
            const dEq = pm.portfolio_return_pct - bm.portfolio_return_pct;
            const busy = actingId === prop.proposal_id;
            return (
              <div
                key={prop.proposal_id}
                className="flex flex-col justify-between rounded-lg border border-gold/40 bg-rail/90 p-3"
              >
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <div className="flex items-center gap-1.5">
                      <span className="rounded bg-gold/20 px-1.5 py-0.5 text-[10px] font-bold text-gold">
                        {prop.strategy_name}
                      </span>
                      <span className="font-mono-num flex items-center gap-1 text-[10px] text-optic">
                        {prop.base_version_id.split("@")[1]?.slice(0, 6) || "v1.0"}
                        <ArrowRight className="h-3 w-3" />
                        <b>{prop.proposed_version_tag}</b>
                      </span>
                    </div>
                    <span className="rounded bg-subtle px-1.5 py-0.5 text-[9.5px] text-ink2">
                      {prop.engine_mode}
                    </span>
                  </div>

                  <div className="mt-1.5 text-xs font-bold text-ink1">{prop.title}</div>
                  <p className="mt-1 whitespace-pre-line text-[11px] leading-relaxed text-ink2">
                    {prop.diagnosis_text}
                  </p>

                  <div className="mt-2 space-y-1 rounded border border-hairline bg-panel p-2 text-[10.5px]">
                    <div className="text-[10px] font-semibold text-ink2">规则优化变动对比：</div>
                    {prop.diff_items.map((df, i) => (
                      <div key={i} className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-ink1">{df.field}：</span>
                        <span className="line-through opacity-65 text-ink2">{df.old}</span>
                        <ArrowRight className="h-2.5 w-2.5 text-gold" />
                        <span className="font-semibold text-gold">{df.new}</span>
                      </div>
                    ))}
                  </div>

                  <div className="font-mono-num mt-2 grid grid-cols-4 gap-1.5 rounded border border-hairline bg-app p-2 text-center text-[10px]">
                    <div>
                      <div className="text-ink2">次日胜率</div>
                      <div className="font-bold text-ink1">{pm.win_rate.toFixed(1)}%</div>
                      <div className={dWin >= 0 ? "text-up" : "text-down"}>
                        {dWin >= 0 ? "+" : ""}
                        {dWin.toFixed(1)}%
                      </div>
                    </div>
                    <div>
                      <div className="text-ink2">次日均益</div>
                      <div className={`font-bold ${pctTone(pm.avg_close_pct)}`}>
                        {fmtPct(pm.avg_close_pct)}
                      </div>
                      <div className={dAvg >= 0 ? "text-up" : "text-down"}>
                        {dAvg >= 0 ? "+" : ""}
                        {dAvg.toFixed(2)}%
                      </div>
                    </div>
                    <div>
                      <div className="text-ink2">大面率</div>
                      <div className="font-bold text-ink1">{pm.big_noodle_rate.toFixed(1)}%</div>
                      <div className={dNoodle <= 0 ? "text-up" : "text-down"}>
                        {dNoodle >= 0 ? "+" : ""}
                        {dNoodle.toFixed(1)}%
                      </div>
                    </div>
                    <div>
                      <div className="text-ink2">模拟仓收益</div>
                      <div className={`font-bold ${pctTone(pm.portfolio_return_pct)}`}>
                        {fmtPct(pm.portfolio_return_pct)}
                      </div>
                      <div className={dEq >= 0 ? "text-up" : "text-down"}>
                        {dEq >= 0 ? "+" : ""}
                        {dEq.toFixed(2)}%
                      </div>
                    </div>
                  </div>
                </div>

                {isAdmin && (
                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-1.5 border-t border-hairline pt-2">
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => onProposalAction(prop.proposal_id, "adopt")}
                        className="flex items-center gap-1 rounded bg-up px-2.5 py-1 text-[11px] font-bold text-white hover:opacity-90 disabled:opacity-40"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        一键升级为主策略
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => onProposalAction(prop.proposal_id, "shadow")}
                        className="flex items-center gap-1 rounded border border-purpleWarn/60 bg-purpleWarn/15 px-2.5 py-1 text-[11px] font-semibold text-purpleWarn hover:bg-purpleWarn hover:text-slate-950 disabled:opacity-40"
                      >
                        <FlaskConical className="h-3.5 w-3.5" />
                        放入影子池跟测
                      </button>
                    </div>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => onProposalAction(prop.proposal_id, "dismiss")}
                      className="flex items-center gap-0.5 rounded px-2 py-1 text-[10.5px] text-ink2 hover:bg-subtle hover:text-ink1"
                    >
                      <X className="h-3 w-3" />
                      暂不采用
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {resolvedProposals.length > 0 && (
        <div className="mt-2.5 flex flex-wrap items-center gap-1.5 border-t border-hairline pt-2 text-[10px] text-ink2">
          <span className="font-semibold">近期进化记录：</span>
          {resolvedProposals.slice(0, 6).map((rp) => (
            <span
              key={rp.proposal_id}
              className="rounded border border-hairline bg-subtle px-1.5 py-0.5"
            >
              {rp.strategy_name} {rp.proposed_version_tag} ·{" "}
              <b
                className={
                  rp.status === "ADOPTED"
                    ? "text-up"
                    : rp.status === "SHADOW"
                    ? "text-purpleWarn"
                    : "text-ink2"
                }
              >
                {rp.status === "ADOPTED" ? "已升级" : rp.status === "SHADOW" ? "影子跟测中" : "已忽略"}
              </b>
            </span>
          ))}
        </div>
      )}
    </section>
  );
}
