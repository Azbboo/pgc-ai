"use client";

import { useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Check, Copy, Download, X } from "lucide-react";
import {
  buildPlaintextCodesCsv,
  CODE_TYPE_LABELS,
  labelOf,
  localDateTimeInputToIso,
  parseNonNegativeInt,
  triggerBlobDownload,
} from "@/components/admin/adminHelpers";
import type { AdminBatchCodeCreateTyped } from "@/components/admin/adminTypes";
import { adminApi } from "@/lib/adminApi";
import { copyTextSafe } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface MembershipCodeBatchDialogsProps {
  batchModalOpen: boolean;
  onBatchModalOpenChange: (open: boolean) => void;
  createdResult: AdminBatchCodeCreateTyped | null;
  onCloseCreatedResult: () => void;
  onBatchCreated: (res: AdminBatchCodeCreateTyped) => Promise<void>;
}

export function MembershipCodeBatchDialogs({
  batchModalOpen,
  onBatchModalOpenChange,
  createdResult,
  onCloseCreatedResult,
  onBatchCreated,
}: MembershipCodeBatchDialogsProps) {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [newType, setNewType] = useState<"MEMBERSHIP" | "INVITE">("MEMBERSHIP");
  const [newPlan, setNewPlan] = useState("pro");
  const [newDays, setNewDays] = useState("30");
  const [newCount, setNewCount] = useState("10");
  const [newMaxUses, setNewMaxUses] = useState("1");
  const [newBatchNo, setNewBatchNo] = useState("");
  const [newExpiresAt, setNewExpiresAt] = useState("");
  const [newNote, setNewNote] = useState("");
  const [generating, setGenerating] = useState(false);
  const [copiedAll, setCopiedAll] = useState(false);

  const handleBatchCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const cnt = parseNonNegativeInt(newCount);
    const maxUses = parseNonNegativeInt(newMaxUses);
    const days = parseNonNegativeInt(newDays);
    if (cnt === null || cnt < 1 || cnt > 200) {
      pushToast({ title: "生成数量需为 1~200 之间的整数", tone: "warn" });
      return;
    }
    if (maxUses === null || maxUses < 1 || maxUses > 10000) {
      pushToast({ title: "最大可用次数需为 1~10000 之间的整数", tone: "warn" });
      return;
    }
    if (newType === "MEMBERSHIP" && (days === null || days < 1 || days > 36500)) {
      pushToast({ title: "会员激活码时长需为 1~36500 天", tone: "warn" });
      return;
    }
    let expiresIso: string | undefined;
    if (newExpiresAt.trim()) {
      const parsed = localDateTimeInputToIso(newExpiresAt);
      if (!parsed) {
        pushToast({ title: "截止有效期格式无效", tone: "warn" });
        return;
      }
      expiresIso = parsed;
    }

    setGenerating(true);
    try {
      const res = await adminApi.batchCreateCodes({
        code_type: newType,
        count: cnt,
        max_uses: newType === "MEMBERSHIP" ? 1 : maxUses,
        plan_code: newType === "MEMBERSHIP" ? newPlan : undefined,
        duration_days: newType === "MEMBERSHIP" ? days : undefined,
        batch_no: newBatchNo.trim() || undefined,
        expires_at: expiresIso,
        note: newNote.trim() || undefined,
      });
      setCopiedAll(false);
      onBatchModalOpenChange(false);
      pushToast({
        title: `已批量生成 ${res.count} 张${labelOf(CODE_TYPE_LABELS, res.code_type)}`,
        tone: "success",
      });
      await onBatchCreated(res);
    } catch (err) {
      pushToast({
        title: "批量制码失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setGenerating(false);
    }
  };

  return (
    <>
      <Dialog.Root open={batchModalOpen} onOpenChange={onBatchModalOpenChange}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-[60] w-[94vw] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-xl border border-hairline bg-panel p-5 text-xs shadow-2xl outline-none">
            <div className="flex items-center justify-between border-b border-hairline pb-3">
              <Dialog.Title className="text-sm font-bold text-ink1">
                批量生成邀请码 / 会员卡密
              </Dialog.Title>
              <Dialog.Close asChild>
                <button type="button" aria-label="关闭" className="rounded p-1 text-ink2">
                  <X className="h-4 w-4" />
                </button>
              </Dialog.Close>
            </div>
            <form onSubmit={(e) => void handleBatchCreate(e)} className="mt-4 space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <label className="space-y-1">
                  <span className="text-[11px] text-ink2">卡密类型</span>
                  <select
                    value={newType}
                    onChange={(e) =>
                      setNewType(e.target.value === "INVITE" ? "INVITE" : "MEMBERSHIP")
                    }
                    className="w-full rounded border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                  >
                    <option value="MEMBERSHIP">会员激活码</option>
                    <option value="INVITE">注册邀请码</option>
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="text-[11px] text-ink2">生成张数（1~200）</span>
                  <input
                    type="number"
                    min={1}
                    max={200}
                    value={newCount}
                    onChange={(e) => setNewCount(e.target.value)}
                    className="font-mono-num w-full rounded border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                  />
                </label>
                {newType === "MEMBERSHIP" ? (
                  <>
                    <label className="space-y-1">
                      <span className="text-[11px] text-ink2">兑换套餐</span>
                      <select
                        value={newPlan}
                        onChange={(e) => setNewPlan(e.target.value)}
                        className="w-full rounded border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                      >
                        <option value="pro">专业版</option>
                        <option value="vip">旗舰版</option>
                      </select>
                    </label>
                    <label className="space-y-1">
                      <span className="text-[11px] text-ink2">有效天数</span>
                      <input
                        type="number"
                        min={1}
                        max={36500}
                        value={newDays}
                        onChange={(e) => setNewDays(e.target.value)}
                        className="font-mono-num w-full rounded border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                      />
                    </label>
                  </>
                ) : (
                  <label className="col-span-2 space-y-1">
                    <span className="text-[11px] text-ink2">单码最大可用次数（1~10000）</span>
                    <input
                      type="number"
                      min={1}
                      max={10000}
                      value={newMaxUses}
                      onChange={(e) => setNewMaxUses(e.target.value)}
                      className="font-mono-num w-full rounded border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                    />
                  </label>
                )}
              </div>
              <div className="grid grid-cols-2 gap-3">
                <label className="space-y-1">
                  <span className="text-[11px] text-ink2">自定义批次号（选填）</span>
                  <input
                    value={newBatchNo}
                    onChange={(e) => setNewBatchNo(e.target.value)}
                    placeholder="留空自动生成"
                    className="font-mono-num w-full rounded border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[11px] text-ink2">截止有效期（选填）</span>
                  <input
                    type="datetime-local"
                    value={newExpiresAt}
                    onChange={(e) => setNewExpiresAt(e.target.value)}
                    className="font-mono-num w-full rounded border border-hairline bg-subtle px-2 py-1.5 text-[11px] text-ink1"
                  />
                </label>
              </div>
              <label className="block space-y-1">
                <span className="text-[11px] text-ink2">发行备注</span>
                <input
                  value={newNote}
                  onChange={(e) => setNewNote(e.target.value)}
                  placeholder="渠道活动或内测批次说明"
                  className="w-full rounded border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                />
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => onBatchModalOpenChange(false)}
                  className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={generating}
                  className="rounded-md bg-optic px-4 py-1.5 font-semibold text-[var(--control-ink)]"
                >
                  {generating ? "生成中..." : "立即生成"}
                </button>
              </div>
            </form>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      <Dialog.Root
        open={createdResult !== null}
        onOpenChange={(o) => !o && onCloseCreatedResult()}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm" />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-[60] max-h-[85vh] w-[94vw] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border border-gold/50 bg-panel p-5 text-xs shadow-2xl outline-none">
            <Dialog.Title className="text-sm font-bold text-gold">
              明文卡密已生成（仅此次完整展示，请立即妥善保存）
            </Dialog.Title>
            <p className="font-mono-num mt-1 text-[11px] text-ink2">
              批次：{createdResult?.batch_no} · 数量：{createdResult?.count} 张
            </p>
            <div className="mt-3 max-h-60 overflow-y-auto rounded-lg border border-hairline bg-subtle p-3 font-mono-num text-xs text-ink1">
              {(createdResult?.codes ?? []).map((code) => (
                <div key={code} className="py-0.5">
                  {code}
                </div>
              ))}
            </div>
            <div className="mt-4 flex flex-wrap justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  if (!createdResult) return;
                  const csv = buildPlaintextCodesCsv(createdResult.batch_no, createdResult.codes);
                  triggerBlobDownload(
                    new Blob([csv], { type: "text/csv;charset=utf-8" }),
                    `${createdResult.batch_no}.csv`
                  );
                }}
                className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink1 hover:border-optic"
              >
                <Download className="h-3.5 w-3.5" />
                导出明细
              </button>
              <button
                type="button"
                onClick={() => {
                  if (!createdResult) return;
                  void copyTextSafe(createdResult.codes.join("\n")).then((ok) => {
                    if (ok) {
                      setCopiedAll(true);
                      pushToast({ title: "已复制全部明文卡密", tone: "success" });
                    }
                  });
                }}
                className="inline-flex items-center gap-1 rounded-md border border-optic/50 bg-optic/15 px-3 py-1.5 font-semibold text-optic"
              >
                {copiedAll ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                {copiedAll ? "已复制" : "一键复制"}
              </button>
              <button
                type="button"
                onClick={onCloseCreatedResult}
                className="rounded-md bg-optic px-4 py-1.5 font-semibold text-[var(--control-ink)]"
              >
                我已保存
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}
