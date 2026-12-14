"use client";

import { useMemo, useState } from "react";
import {
  ArchiveX,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  GitBranch,
  History,
  RotateCcw,
  Sparkles,
} from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { ShadowForwardEval, StrategyEvolutionPayload } from "@/types/terminal";
import { EvolutionProposalCard } from "./EvolutionProposalCard";
import { groupVersionsByStrategy, pctTone } from "./strategyEvolutionUtils";

function parseShadowForward(summary: Record<string, unknown>): ShadowForwardEval | null {
  const raw = summary?.shadow_forward;
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Partial<ShadowForwardEval>;
  if (typeof obj.verdict_label !== "string") return null;
  return obj as ShadowForwardEval;
}

interface StrategyEvolutionLabSectionProps {
  evo: StrategyEvolutionPayload;
  focusedStrategy: string;
  isAdmin: boolean;
  actingId: string | null;
  onClearFocus: () => void;
  onProposalAction: (proposalId: string, action: "adopt" | "shadow" | "dismiss") => void;
  onRollback: (versionId: string) => void;
  onRetireShadow: (versionId: string) => void;
}

export function StrategyEvolutionLabSection({
  evo,
  focusedStrategy,
  isAdmin,
  actingId,
  onClearFocus,
  onProposalAction,
  onRollback,
  onRetireShadow,
}: StrategyEvolutionLabSectionProps) {
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({});
  const [showResolved, setShowResolved] = useState(false);

  const allPending = useMemo(
    () => (evo.proposals ?? []).filter((p) => p.status === "PROPOSED"),
    [evo.proposals]
  );
  const pendingProposals = useMemo(
    () =>
      focusedStrategy !== "ALL" ? allPending.filter((p) => p.strategy_id === focusedStrategy) : allPending,
    [allPending, focusedStrategy]
  );
  const resolvedProposals = useMemo(() => {
    const list = (evo.proposals ?? []).filter((p) => p.status !== "PROPOSED");
    return focusedStrategy !== "ALL" ? list.filter((p) => p.strategy_id === focusedStrategy) : list;
  }, [evo.proposals, focusedStrategy]);

  const versionGroups = useMemo(
    () => groupVersionsByStrategy(evo.version_tree ?? [], focusedStrategy),
    [evo.version_tree, focusedStrategy]
  );

  const toggleGroup = (sid: string, open: boolean) =>
    setExpandedGroups((prev) => ({ ...prev, [sid]: !open }));

  return (
    <div className="space-y-3">
      {/* Section 1: Pending Proposals */}
      <section className="panel-card p-3">
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Sparkles className="h-3.5 w-3.5 text-gold" />
            <span className="text-xs font-bold text-ink1">
              {isAdmin ? "待审提案与历史对照" : "近期进化提案与动态"}
            </span>
            {pendingProposals.length > 0 && (
              <span className="font-mono-num tabular-nums rounded bg-up/15 px-1.5 py-0.5 text-[10px] font-bold text-up">
                {pendingProposals.length} 项待审
              </span>
            )}
          </div>
          {focusedStrategy !== "ALL" && allPending.length > pendingProposals.length && (
            <button
              type="button"
              onClick={onClearFocus}
              className="text-[10.5px] font-medium text-optic hover:underline"
            >
              查看全部策略提案（共 {allPending.length} 项）
            </button>
          )}
        </div>

        {pendingProposals.length === 0 ? (
          <div className="rounded-md border border-dashed border-hairline bg-subtle/25 py-6 text-center text-[11px] text-ink2">
            {focusedStrategy !== "ALL"
              ? "当前选中策略暂无待审提案，可点击左栏「全部策略总览」查看其他策略动态。"
              : isAdmin
                ? "暂无待审建议。完成策略验证后，新提案会出现在这里。"
                : "暂无待审的参数调整提案。"}
          </div>
        ) : (
          <div className="space-y-2.5">
            {pendingProposals.map((prop) => (
              <EvolutionProposalCard
                key={prop.proposal_id}
                prop={prop}
                isAdmin={isAdmin}
                busy={actingId === prop.proposal_id}
                onProposalAction={onProposalAction}
              />
            ))}
          </div>
        )}
      </section>

      {/* Section 2: Scoped Vertical Version Timeline */}
      <section className="panel-card p-3">
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <GitBranch className="h-3.5 w-3.5 text-optic" />
            <span className="text-xs font-bold text-ink1">策略版本演进时间线</span>
            <span className="font-mono-num tabular-nums rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
              {versionGroups.length} 套策略 · {versionGroups.reduce((s, g) => s + g.versions.length, 0)}{" "}
              个版本
            </span>
          </div>
          {focusedStrategy === "ALL" && versionGroups.length > 0 && (
            <span className="text-[10px] text-ink2">点击策略行展开版本演进链</span>
          )}
        </div>

        {versionGroups.length === 0 ? (
          <div className="rounded-md border border-dashed border-hairline py-6 text-center text-[11px] text-ink2">
            暂无已记录的策略版本。
          </div>
        ) : (
          <div className="space-y-1.5">
            {versionGroups.map((grp, grpIdx) => {
              const isOpen = expandedGroups[grp.strategy_id] ?? (focusedStrategy !== "ALL" || grpIdx === 0);
              return (
                <div key={grp.strategy_id} className="overflow-hidden rounded-[var(--subtle-radius)] bg-subtle/60">
                  <button
                    type="button"
                    aria-expanded={isOpen}
                    onClick={() => toggleGroup(grp.strategy_id, isOpen)}
                    className="flex w-full flex-wrap items-center justify-between gap-2 px-3 py-3 text-left transition-colors hover:bg-subtle/60"
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      {isOpen ? (
                        <ChevronDown className="h-3.5 w-3.5 shrink-0 text-ink2" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5 shrink-0 text-ink2" />
                      )}
                      <span className="truncate text-[11.5px] font-bold text-ink1">{grp.strategy_name}</span>
                      <span className="font-mono-num tabular-nums rounded bg-up/15 px-1.5 py-0.5 text-[9.5px] font-bold text-up">
                        当前 {grp.activeVersionTag}
                      </span>
                      {grp.shadowCount > 0 && (
                        <span className="rounded bg-purpleWarn/15 px-1.5 py-0.5 text-[9.5px] font-semibold text-purpleWarn">
                          {grp.shadowCount} 影子跟测
                        </span>
                      )}
                    </div>
                    <span className="font-mono-num tabular-nums shrink-0 text-[10px] text-ink2">
                      共 {grp.versions.length} 版
                    </span>
                  </button>

                  {isOpen && (
                    <div className="bg-panel/70 px-3 py-2">
                      <ol className="relative space-y-2 border-l border-hairline pl-4">
                        {grp.versions.map((v) => {
                          const summ = v.summary as Record<string, unknown>;
                          const portRet = Number(summ?.portfolio_return_pct);
                          const winRate = Number(summ?.win_rate ?? 0);
                          const shadowFwd = v.status === "SHADOW" ? parseShadowForward(summ) : null;
                          const shadowTone =
                            shadowFwd?.verdict === "READY_TO_PROMOTE"
                              ? "border-up/40 bg-up/15 text-up"
                              : shadowFwd?.verdict === "RECOMMEND_RETIRE"
                                ? "border-down/40 bg-down/15 text-down"
                                : "border-purpleWarn/40 bg-purpleWarn/15 text-purpleWarn";
                          const dotCls =
                            v.status === "ACTIVE"
                              ? "border-up bg-up"
                              : v.status === "SHADOW"
                                ? "border-purpleWarn bg-purpleWarn"
                                : "border-hairline bg-panel";
                          return (
                            <li
                              key={v.version_id}
                              className="relative flex flex-wrap items-center justify-between gap-2 rounded-md border border-hairline/70 bg-rail/60 px-2.5 py-2 text-[10.5px]"
                            >
                              <span
                                className={`absolute -left-[21px] top-3.5 h-2.5 w-2.5 rounded-full border-2 ${dotCls}`}
                              />
                              <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <span className="font-mono-num tabular-nums font-bold text-optic">{v.version_tag}</span>
                                  <span
                                    className={`rounded px-1.5 py-0.5 text-[9px] font-bold ${
                                      v.status === "ACTIVE"
                                        ? "bg-up/15 text-up"
                                        : v.status === "SHADOW"
                                          ? "bg-purpleWarn/15 text-purpleWarn"
                                          : "bg-subtle text-ink2"
                                    }`}
                                  >
                                    {v.status === "ACTIVE"
                                      ? "当前生效"
                                      : v.status === "SHADOW"
                                        ? "影子跟测"
                                        : "已归档"}
                                  </span>
                                  {Number.isFinite(portRet) && Number(summ?.verified_picks) > 0 && (
                                    <span className="font-mono-num tabular-nums text-[10px] text-ink2">
                                      模拟 <b className={pctTone(portRet)}>{fmtPct(portRet)}</b>
                                      {" · "}回测胜率{" "}
                                      {Number.isFinite(winRate) && Number(summ?.verified_picks) > 0
                                        ? winRate.toFixed(1) + "%"
                                        : "待验证"}
                                    </span>
                                  )}
                                </div>
                                <div className="mt-0.5 text-[10.5px] text-ink2">
                                  {v.change_note || "基线默认规则版本"}
                                </div>
                                {shadowFwd && (
                                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                                    <span
                                      className={`rounded border px-1.5 py-0.5 text-[9.5px] font-semibold ${shadowTone}`}
                                    >
                                      {shadowFwd.verdict_label}
                                    </span>
                                    {shadowFwd.forward_picks > 0 && (
                                      <span className="font-mono-num tabular-nums text-[9.5px] text-ink2">
                                        可比日上涨占比 {Number(shadowFwd.shadow_win_rate ?? 0).toFixed(1)}% ·
                                        平均涨跌 {fmtPct(Number(shadowFwd.shadow_avg_close_pct ?? 0))} · 超额{" "}
                                        {Number(shadowFwd.excess_avg_close_pct ?? 0) >= 0 ? "+" : ""}
                                        {Number(shadowFwd.excess_avg_close_pct ?? 0).toFixed(2)}%
                                      </span>
                                    )}
                                  </div>
                                )}
                              </div>

                              {isAdmin && v.status === "SHADOW" && (
                                <div className="flex shrink-0 items-center gap-1.5">
                                  <button
                                    type="button"
                                    disabled={actingId === v.version_id}
                                    title={shadowFwd?.verdict_label}
                                    onClick={() => onRollback(v.version_id)}
                                    className="flex items-center gap-1 rounded bg-up px-2 py-1 text-[10px] font-bold text-white hover:opacity-90 disabled:opacity-40"
                                  >
                                    <CheckCircle2 className="h-3 w-3" />
                                    {shadowFwd?.verdict === "READY_TO_PROMOTE" ? "转正启用" : "核对转正条件"}
                                  </button>
                                  <button
                                    type="button"
                                    disabled={actingId === v.version_id}
                                    onClick={() => onRetireShadow(v.version_id)}
                                    className="flex items-center gap-1 rounded border border-down/50 bg-down/10 px-2 py-1 text-[10px] font-semibold text-down hover:bg-down hover:text-white disabled:opacity-40"
                                  >
                                    <ArchiveX className="h-3 w-3" />
                                    淘汰归档
                                  </button>
                                </div>
                              )}

                              {isAdmin &&
                                v.status === "ARCHIVED" &&
                                (!v.version_id.includes("@shadow-") || v.promoted_at) && (
                                  <button
                                    type="button"
                                    disabled={actingId === v.version_id}
                                    onClick={() => onRollback(v.version_id)}
                                    className="flex shrink-0 items-center gap-1 rounded border border-optic/50 bg-optic/10 px-2 py-1 text-[10px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)] disabled:opacity-40"
                                  >
                                    <RotateCcw className="h-3 w-3" />
                                    回滚启用
                                  </button>
                                )}
                            </li>
                          );
                        })}
                      </ol>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Section 3: Collapsible Resolved Proposals Archive */}
      {resolvedProposals.length > 0 && (
        <section className="panel-card px-3 py-2">
          <button
            type="button"
            onClick={() => setShowResolved((v) => !v)}
            className="flex w-full items-center justify-between text-[11px] text-ink2 hover:text-ink1"
          >
            <span className="flex items-center gap-1.5 font-semibold">
              <History className="h-3.5 w-3.5 text-ink2" />
              已处理进化记录（{resolvedProposals.length}）
            </span>
            {showResolved ? (
              <ChevronDown className="h-3.5 w-3.5" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" />
            )}
          </button>

          {showResolved && (
            <div className="mt-2 flex flex-wrap gap-1.5 border-t border-hairline pt-2 text-[10px] text-ink2">
              {resolvedProposals.slice(0, 12).map((rp) => (
                <span
                  key={rp.proposal_id}
                  className="rounded border border-hairline bg-subtle/60 px-2 py-0.5"
                >
                  {rp.strategy_name} <span className="font-mono-num tabular-nums">{rp.proposed_version_tag}</span> ·{" "}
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
      )}
    </div>
  );
}
