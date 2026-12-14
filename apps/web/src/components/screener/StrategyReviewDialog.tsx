"use client";

import * as Dialog from "@/components/shared/ControlledDialog";
import { useEffect, useState } from "react";
import { ArrowRight, CircleAlert, RefreshCw, X } from "lucide-react";
import type { ApiStrategyImpact } from "@pgc-ai/api-contract";
import { adminRequest } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AdminEvolutionMutationResponse } from "@/components/admin/adminTypes";

export interface ReviewTarget {
  ref: string;
  action: ApiStrategyImpact["action"];
}

async function submit({ ref, action }: ReviewTarget, review_key: string) {
  const version = action === "retire" || action === "rollback";
  const encoded = encodeURIComponent(ref);
  return adminRequest<AdminEvolutionMutationResponse>(
    version
      ? "/strategy/versions/" + encoded + "/" + action
      : "/strategy/evolution/proposals/" + encoded + "/action",
    {
      method: "POST",
      body: JSON.stringify(version ? { review_key } : { review_key, action }),
    }
  );
}

type Props = {
  target: ReviewTarget;
  close: () => void;
  onSaved: (res: AdminEvolutionMutationResponse) => void;
};

export function StrategyReviewDialog({ target, close, onSaved }: Props) {
  const toast = useTerminalStore((s) => s.pushToast);
  const [impact, setImpact] = useState<ApiStrategyImpact>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const { ref, action } = target;

  useEffect(() => {
    let active = true;
    setError("");
    setImpact(undefined);
    void adminRequest<ApiStrategyImpact>("/strategy/impact?" + new URLSearchParams({ ref, action }))
      .then((r) => {
        if (active) setImpact(r);
      })
      .catch((e) => {
        if (active) setError(e instanceof Error ? e.message : "暂时无法预览");
      });
    return () => {
      active = false;
    };
  }, [ref, action, revision]);

  async function save() {
    if (!impact?.eligible || busy || error) return;
    setBusy(true);
    try {
      const result = await submit(target, impact.review_key);
      toast({
        title: result.message,
        description: result.queued_rescan ? "验证任务已提交，请稍后查看结果。" : result.warning,
        tone:
          result.warning || result.rescan_state === "failed"
            ? "warn"
            : result.queued_rescan
              ? "info"
              : "success",
      });
      onSaved(result);
      close();
    } catch (e) {
      setError(e instanceof Error ? e.message : "暂时无法处理，请重新核对");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog.Root
      open
      onOpenChange={(isOpen) => {
        if (!busy && !isOpen) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[130] bg-black/50 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[131] max-h-[90dvh] w-[min(540px,95vw)] -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-[var(--desk-round)] bg-panel p-5 text-xs leading-relaxed text-ink1 shadow-2xl focus:outline-none">
          <div className="flex items-center justify-between gap-3">
            <Dialog.Title className="text-base font-semibold">
              {impact?.instruction ?? "核对策略变更"}
            </Dialog.Title>
            <Dialog.Close disabled={busy} className="desk-button" aria-label="关闭预览">
              <X size={16} />
            </Dialog.Close>
          </div>
          <Dialog.Description className="mt-1 leading-6 text-ink2">
            {impact?.effect ?? (error ? "本次操作未执行" : "正在读取版本与验证依据…")}
          </Dialog.Description>
          {impact && (
            <>
              <div className="my-4 flex flex-wrap items-center gap-2 rounded-[var(--subtle-radius)] bg-optic/10 p-3 text-optic">
                <strong className="mr-auto text-sm">{impact.strategy_name}</strong>
                <span className="font-mono-num tabular-nums">{impact.current_version}</span>
                <ArrowRight size={14} />
                <span className="font-mono-num tabular-nums">{impact.target_version}</span>
              </div>
              <dl className="space-y-2">
                {Object.entries(impact.evidence).map(([k, v]) => (
                  <div key={k} className="grid grid-cols-[7.2em_1fr] gap-2">
                    <dt className="text-ink2">{k}</dt>
                    <dd className="font-mono-num tabular-nums">{v}</dd>
                  </div>
                ))}
              </dl>
              {!!impact.changes.length && (
                <div className="mt-4 rounded-[var(--subtle-radius)] bg-subtle px-3 py-2">
                  <div className="grid grid-cols-3 gap-2 py-1.5 text-ink2">
                    <span>条件</span>
                    <span>生效版本</span>
                    <span>目标版本</span>
                  </div>
                  {impact.changes.map((row, i) => (
                    <div className="grid grid-cols-3 gap-2 py-1.5 [overflow-wrap:anywhere]" key={i}>
                      <span>{row.label}</span>
                      <span className="font-mono-num tabular-nums">{row.before}</span>
                      <span className="font-mono-num tabular-nums text-optic">{row.after}</span>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
          {(error || impact?.reason) && (
            <p className="mt-3 flex items-start gap-2 rounded-[var(--subtle-radius)] bg-gold/10 p-3 text-gold" role="alert">
              <CircleAlert size={15} className="mt-0.5 shrink-0" />
              {error || impact?.reason}
            </p>
          )}
          <div className="mt-5 flex justify-end gap-3">
            <Dialog.Close disabled={busy} className="desk-button">
              取消
            </Dialog.Close>
            {error ? (
              <button className="desk-button" onClick={() => setRevision((x) => x + 1)}>
                <RefreshCw size={14} />
                重新预览
              </button>
            ) : (
              impact?.eligible && (
                <button
                  onClick={save}
                  disabled={busy}
                  className="rounded-lg bg-optic px-4 py-2 font-semibold text-[var(--control-ink)] disabled:opacity-50"
                >
                  {busy ? "正在提交…" : "确认" + impact.instruction}
                </button>
              )
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
