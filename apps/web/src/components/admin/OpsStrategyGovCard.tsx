"use client";

import { useCallback, useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { CheckCircle2, FlaskConical, RefreshCw, RotateCcw, Sparkles, X } from "lucide-react";
import { fmtDateTime, fmtSafeFloat } from "@/components/admin/adminHelpers";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { StrategyEvolutionPayload, StrategyVersionRecord } from "@/types/screener";

interface OpsStrategyGovCardProps {
  onMutated?: () => Promise<void>;
}

export function OpsStrategyGovCard({ onMutated }: OpsStrategyGovCardProps) {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [evo, setEvo] = useState<StrategyEvolutionPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [actingId, setActingId] = useState<string | null>(null);
  const [rollbackTarget, setRollbackTarget] = useState<StrategyVersionRecord | null>(null);

  const loadEvolution = useCallback(async () => {
    setLoading(true);
    try {
      const res = await adminApi.getStrategyEvolution();
      setEvo(res);
    } catch (err) {
      pushToast({
        title: "加载策略自进化状态失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setLoading(false);
    }
  }, [pushToast]);

  useEffect(() => {
    void loadEvolution();
  }, [loadEvolution]);

  const handleRun = async () => {
    setRunning(true);
    try {
      const res = await adminApi.runStrategyEvolution({
        days: 45,
        force_rescan: false,
        hydrate_remote: true,
        polish_with_llm: true,
      });
      setEvo(res.evolution);
      pushToast({
        title: "策略验真与进化评估完成",
        description: `待审批提案 ${res.evolution.pending_count} 项`,
        tone: "success",
      });
      if (onMutated) await onMutated();
    } catch (err) {
      pushToast({
        title: "触发策略进化失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setRunning(false);
    }
  };

  const handleProposalAction = async (proposalId: string, action: "adopt" | "shadow" | "dismiss") => {
    setActingId(proposalId);
    try {
      const res = await adminApi.actOnEvolutionProposal(proposalId, { action });
      setEvo(res.evolution);
      pushToast({ title: res.message, tone: action === "dismiss" ? "info" : "success" });
      if (onMutated) await onMutated();
    } catch (err) {
      pushToast({
        title: "执行提案审批失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setActingId(null);
    }
  };

  const handleConfirmRollback = async () => {
    if (!rollbackTarget) return;
    setActingId(rollbackTarget.version_id);
    try {
      const res = await adminApi.rollbackStrategyVersion(rollbackTarget.version_id);
      setEvo(res.evolution);
      pushToast({ title: res.message, tone: "success" });
      setRollbackTarget(null);
      if (onMutated) await onMutated();
    } catch (err) {
      pushToast({
        title: "策略版本回滚失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setActingId(null);
    }
  };

  const pendingProposals = (evo?.proposals ?? []).filter((p) => p.status === "PROPOSED");
  const versions = evo?.version_tree ?? [];

  return (
    <section className="panel-card space-y-4 p-4 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-3">
        <div>
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-gold" />
            <h2 className="text-sm font-bold text-ink1">策略自进化审批与版本治理</h2>
            <span className="font-mono-num rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold">
              待审批 {evo?.pending_count ?? 0}
            </span>
          </div>
          <p className="mt-0.5 text-[11px] text-ink2">{evo?.overall_brief || "集中审批策略优化提案、管理影子赛马与版本回滚"}</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadEvolution()}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 hover:border-optic"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>
          <button
            type="button"
            disabled={running}
            onClick={() => void handleRun()}
            className="inline-flex items-center gap-1 rounded-md bg-gold px-3 py-1.5 font-semibold text-slate-950 hover:opacity-90 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${running ? "animate-spin" : ""}`} />
            {running ? "评估中..." : "立即触发验真进化"}
          </button>
        </div>
      </div>

      {/* Pending Proposals */}
      <div className="space-y-2">
        <div className="font-semibold text-ink1">待审批进化提案 ({pendingProposals.length})</div>
        {pendingProposals.length === 0 ? (
          <div className="subtle-card py-6 text-center text-ink2">当前暂无待审批策略提案</div>
        ) : (
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            {pendingProposals.map((p) => (
              <div key={p.proposal_id} className="subtle-card space-y-2 p-3">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="font-bold text-ink1">{p.title}</div>
                    <div className="font-mono-num text-[10.5px] text-ink2">
                      {p.strategy_name} · 目标版本 {p.proposed_version_tag}
                    </div>
                  </div>
                  <span className="font-mono-num rounded bg-panel px-1.5 py-0.5 text-[10px] text-optic">
                    胜率 {fmtSafeFloat(p.proposed_metrics?.win_rate)}%
                  </span>
                </div>
                <p className="text-[11px] leading-relaxed text-ink2">{p.diagnosis_text}</p>
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <button
                    type="button"
                    disabled={actingId === p.proposal_id}
                    onClick={() => void handleProposalAction(p.proposal_id, "adopt")}
                    className="inline-flex items-center gap-1 rounded bg-down px-2.5 py-1 text-[11px] font-semibold text-white disabled:opacity-50"
                  >
                    <CheckCircle2 className="h-3 w-3" />
                    采纳上线
                  </button>
                  <button
                    type="button"
                    disabled={actingId === p.proposal_id}
                    onClick={() => void handleProposalAction(p.proposal_id, "shadow")}
                    className="inline-flex items-center gap-1 rounded border border-purpleWarn/50 bg-purpleWarn/15 px-2.5 py-1 text-[11px] font-semibold text-purpleWarn disabled:opacity-50"
                  >
                    <FlaskConical className="h-3 w-3" />
                    影子赛马
                  </button>
                  <button
                    type="button"
                    disabled={actingId === p.proposal_id}
                    onClick={() => void handleProposalAction(p.proposal_id, "dismiss")}
                    className="inline-flex items-center gap-1 rounded border border-hairline bg-panel px-2.5 py-1 text-[11px] text-ink2 hover:text-ink1 disabled:opacity-50"
                  >
                    <X className="h-3 w-3" />
                    忽略
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Version Tree */}
      <div className="space-y-2">
        <div className="font-semibold text-ink1">策略版本台账 ({versions.length})</div>
        <div className="max-h-56 overflow-auto rounded-lg border border-hairline">
          <table className="w-full border-collapse text-[11px]">
            <thead className="sticky top-0 border-b border-hairline bg-rail text-left text-ink2">
              <tr>
                <th className="px-3 py-1.5">策略</th>
                <th className="px-3 py-1.5">版本</th>
                <th className="px-3 py-1.5">状态</th>
                <th className="px-3 py-1.5">变更说明</th>
                <th className="px-3 py-1.5">时间</th>
                <th className="px-3 py-1.5 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {versions.length === 0 ? (
                <tr><td colSpan={6} className="py-5 text-center text-ink2">暂无策略版本记录</td></tr>
              ) : (
                versions.map((v) => (
                  <tr key={v.version_id}>
                    <td className="px-3 py-1.5 font-medium text-ink1">{v.strategy_name}</td>
                    <td className="font-mono-num px-3 py-1.5 text-ink1">{v.version_tag}</td>
                    <td className="px-3 py-1.5">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                          v.status === "ACTIVE"
                            ? "bg-down/15 text-down"
                            : v.status === "SHADOW"
                            ? "bg-purpleWarn/15 text-purpleWarn"
                            : "bg-subtle text-ink2"
                        }`}
                      >
                        {v.status}
                      </span>
                    </td>
                    <td className="max-w-xs truncate px-3 py-1.5 text-ink2">{v.change_note || "--"}</td>
                    <td className="font-mono-num px-3 py-1.5 text-ink2">{fmtDateTime(v.created_at, true)}</td>
                    <td className="px-3 py-1.5 text-right">
                      {v.status !== "ACTIVE" && (
                        <button
                          type="button"
                          onClick={() => setRollbackTarget(v)}
                          className="inline-flex items-center gap-1 rounded border border-optic/50 bg-optic/10 px-2 py-0.5 text-[10.5px] text-optic hover:bg-optic/20"
                        >
                          <RotateCcw className="h-3 w-3" />
                          切换回滚
                        </button>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <Dialog.Root open={rollbackTarget !== null} onOpenChange={(o) => !o && setRollbackTarget(null)}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-[60] w-[92vw] max-w-sm -translate-x-1/2 -translate-y-1/2 rounded-xl border border-hairline bg-panel p-5 text-xs shadow-2xl outline-none">
            <Dialog.Title className="text-sm font-bold text-ink1">确认回滚策略版本</Dialog.Title>
            <p className="mt-2 text-ink2">
              确定将 <b className="text-ink1">{rollbackTarget?.strategy_name}</b> 切换回版本{" "}
              <b className="font-mono-num text-optic">{rollbackTarget?.version_tag}</b> 吗？
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button type="button" onClick={() => setRollbackTarget(null)} className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2">取消</button>
              <button
                type="button"
                disabled={actingId === rollbackTarget?.version_id}
                onClick={() => void handleConfirmRollback()}
                className="rounded-md bg-optic px-4 py-1.5 font-semibold text-slate-950"
              >
                {actingId ? "切换中..." : "确认切换"}
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </section>
  );
}
