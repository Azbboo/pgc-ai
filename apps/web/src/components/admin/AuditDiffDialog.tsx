"use client";

import * as Dialog from "@/components/shared/ControlledDialog";
import { FileDiff, X } from "lucide-react";
import {
  buildAuditDiff,
  CATEGORY_LABELS,
  fmtDateTime,
  fmtLatencyMs,
  labelOf,
  OUTCOME_LABELS,
} from "@/components/admin/adminHelpers";
import type { AdminAuditLogRecord } from "@/components/admin/adminTypes";

interface AuditDiffDialogProps {
  log: AdminAuditLogRecord | null;
  onClose: () => void;
}

export function AuditDiffDialog({ log, onClose }: AuditDiffDialogProps) {
  const diff = log ? buildAuditDiff(log.before_json, log.after_json) : null;

  return (
    <Dialog.Root open={log !== null} onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[60] max-h-[88vh] w-[95vw] max-w-3xl -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border border-hairline bg-panel p-5 text-xs shadow-2xl outline-none">
          <div className="flex items-center justify-between border-b border-hairline pb-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              <FileDiff className="h-4 w-4 text-optic" />
              变更前 / 变更后对比与事件详情
            </Dialog.Title>
            <Dialog.Close asChild>
              <button type="button" aria-label="关闭" className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1">
                <X className="h-4 w-4" />
              </button>
            </Dialog.Close>
          </div>

          {log && diff && (
            <div className="mt-4 space-y-4">
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <div className="subtle-card p-2.5">
                  <div className="text-[10px] text-ink2">日志分类</div>
                  <div className="mt-0.5 font-semibold text-ink1">{labelOf(CATEGORY_LABELS, log.category)}</div>
                </div>
                <div className="subtle-card p-2.5">
                  <div className="text-[10px] text-ink2">执行动作</div>
                  <div className="font-mono-num mt-0.5 font-semibold text-ink1">{log.action}</div>
                </div>
                <div className="subtle-card p-2.5">
                  <div className="text-[10px] text-ink2">结果状态</div>
                  <div className="mt-0.5 font-semibold text-ink1">{labelOf(OUTCOME_LABELS, log.outcome)}</div>
                </div>
                <div className="subtle-card p-2.5">
                  <div className="text-[10px] text-ink2">耗时 / 时间</div>
                  <div className="font-mono-num mt-0.5 text-ink1">
                    {fmtLatencyMs(log.latency_ms)} · {fmtDateTime(log.created_at, true)}
                  </div>
                </div>
              </div>

              <div className="subtle-card grid grid-cols-1 gap-2 p-3 sm:grid-cols-3">
                <div>
                  <span className="text-ink2">操作人：</span>
                  <span className="font-mono-num text-ink1">{log.actor_username || log.actor_user_id || "--"}</span>
                </div>
                <div>
                  <span className="text-ink2">目标用户：</span>
                  <span className="font-mono-num text-ink1">{log.target_user_id || "--"}</span>
                </div>
                <div>
                  <span className="text-ink2">资源对象：</span>
                  <span className="font-mono-num text-ink1">
                    {log.resource_type || "--"} / {log.resource_id || "--"}
                  </span>
                </div>
              </div>

              {log.detail_json && (
                <div className="space-y-1">
                  <div className="text-[11px] font-semibold text-ink2">附加明细</div>
                  <pre className="font-mono-num max-h-32 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-hairline bg-subtle p-3 text-[11px] text-ink1">
                    {log.detail_json}
                  </pre>
                </div>
              )}

              <div className="space-y-2">
                <div className="text-[11px] font-semibold text-ink2">变更前 / 变更后对比</div>
                {diff.structured && diff.entries.length > 0 ? (
                  <div className="overflow-x-auto rounded-lg border border-hairline">
                    <table className="w-full border-collapse text-[11px]">
                      <thead className="border-b border-hairline bg-rail text-left text-ink2">
                        <tr>
                          <th className="px-3 py-2">字段</th>
                          <th className="px-3 py-2">变更前</th>
                          <th className="px-3 py-2">变更后</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-hairline/60">
                        {diff.entries.map((row) => (
                          <tr key={row.key} className={row.changed ? "bg-gold/5" : ""}>
                            <td className="font-mono-num px-3 py-2 font-semibold text-ink1">{row.key}</td>
                            <td className="font-mono-num break-all px-3 py-2 text-ink2">{row.beforeText}</td>
                            <td
                              className={`font-mono-num break-all px-3 py-2 ${
                                row.changed ? "font-semibold text-gold" : "text-ink1"
                              }`}
                            >
                              {row.afterText}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <div className="text-[10px] text-ink2">变更前快照</div>
                      <pre className="font-mono-num max-h-44 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-hairline bg-subtle p-2.5 text-[11px] text-ink2">
                        {diff.rawBefore}
                      </pre>
                    </div>
                    <div className="space-y-1">
                      <div className="text-[10px] text-ink2">变更后快照</div>
                      <pre className="font-mono-num max-h-44 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-hairline bg-subtle p-2.5 text-[11px] text-ink1">
                        {diff.rawAfter}
                      </pre>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
