"use client";

import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ApiUsPositionItem } from "@pgc-ai/api-contract";
import { ApiError } from "@/lib/httpClient";
import { usApi } from "@/lib/usApi";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";

export type PositionDialogMode = "close" | "review" | "delete" | null;

interface UsPositionCloseDialogProps {
  mode: PositionDialogMode;
  position: ApiUsPositionItem | null;
  accessToken: string | null;
  onCloseDialog: () => void;
  onSuccess: () => Promise<void> | void;
  onUnauthorized: (reason: string) => void;
}

export function UsPositionCloseDialog({
  mode,
  position,
  accessToken,
  onCloseDialog,
  onSuccess,
  onUnauthorized,
}: UsPositionCloseDialogProps) {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [closePrice, setClosePrice] = useState("");
  const [reviewNote, setReviewNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!position || !mode) return;
    const defaultExit = position.mark_price ?? position.entry_price;
    setClosePrice(defaultExit != null && Number.isFinite(defaultExit) ? String(defaultExit) : "1.00");
    setReviewNote(position.review_note || "");
  }, [position, mode]);

  const handleConfirmClose = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!position) return;
    if (!accessToken) {
      onCloseDialog();
      onUnauthorized("登录后可操作模拟账本平仓");
      return;
    }
    if (closePrice.trim() === "") {
      pushToast({ title: "请输入有效的平仓价格（>= 0）", tone: "warn" });
      return;
    }
    const price = Number(closePrice);
    if (!Number.isFinite(price) || price < 0) {
      pushToast({ title: "请输入有效的平仓价格（>= 0）", tone: "warn" });
      return;
    }
    setBusy(true);
    try {
      await usApi.closePosition(accessToken, position.position_id, {
        close_price: price,
        exit_price: price,
        review_note: reviewNote.trim(),
      });
      pushToast({
        title: `已平仓：${position.underlying} ${position.strike}${position.option_type === "call" ? "C" : "P"}`,
        tone: "success",
      });
      onCloseDialog();
      await onSuccess();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onCloseDialog();
        onUnauthorized("登录状态已过期，请重新登录");
        return;
      }
      if (err instanceof ApiError && err.status === 409) {
        pushToast({ title: "该持仓已平仓", description: "已为您同步最新账本状态", tone: "info" });
        onCloseDialog();
        await onSuccess();
        return;
      }
      pushToast({
        title: "平仓操作失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleSaveReview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!position) return;
    if (!accessToken) {
      onCloseDialog();
      onUnauthorized("登录后可保存持仓复盘备注");
      return;
    }
    setBusy(true);
    try {
      await usApi.patchPosition(accessToken, position.position_id, reviewNote.trim());
      pushToast({ title: "复盘笔记已保存", tone: "success" });
      onCloseDialog();
      await onSuccess();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onCloseDialog();
        onUnauthorized("登录状态已过期，请重新登录");
        return;
      }
      pushToast({
        title: "保存复盘失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!position) return;
    if (!accessToken) {
      onCloseDialog();
      onUnauthorized("登录后可删除模拟持仓记录");
      return;
    }
    setBusy(true);
    try {
      await usApi.deletePosition(accessToken, position.position_id);
      pushToast({ title: "已删除该模拟持仓记录", tone: "info" });
      onCloseDialog();
      await onSuccess();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onCloseDialog();
        onUnauthorized("登录状态已过期，请重新登录");
        return;
      }
      pushToast({
        title: "删除失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog.Root open={Boolean(mode && position)} onOpenChange={(o) => !o && onCloseDialog()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-24 z-50 w-[92vw] max-w-md -translate-x-1/2 rounded-xl border border-hairline bg-panel p-4 text-xs shadow-2xl outline-none">
          <div className="flex items-center justify-between border-b border-hairline pb-2.5">
            <Dialog.Title className="text-sm font-bold text-ink1">
              {mode === "close" && "模拟持仓平仓与复盘"}
              {mode === "review" && "编辑持仓复盘笔记"}
              {mode === "delete" && "确认删除模拟记录"}
            </Dialog.Title>
            <Dialog.Close className="rounded p-1 text-ink2 hover:text-ink1">
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          {position && (
            <div className="mt-3 rounded border border-hairline bg-subtle/60 px-3 py-2 text-[11px]">
              <div className="font-mono-num font-bold text-ink1">{position.occ_symbol}</div>
              <div className="font-mono-num mt-0.5 text-ink2">
                {position.side === "BUY" ? "买入" : "卖出"} {position.contracts} 张 · 开仓价{" "}
                {fmtUsd(position.entry_price)} · 到期 {position.expiration}
              </div>
            </div>
          )}

          {mode === "close" && (
            <form onSubmit={handleConfirmClose} className="mt-3 space-y-3">
              <div>
                <label className="text-[11px] text-ink2">平仓价（美元/股）</label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  required
                  value={closePrice}
                  onChange={(e) => setClosePrice(e.target.value)}
                  placeholder="输入平仓价，如 3.25"
                  className="font-mono-num mt-1 w-full rounded border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
                />
              </div>
              <div>
                <label className="text-[11px] text-ink2">平仓复盘备注（可选）</label>
                <textarea
                  rows={3}
                  value={reviewNote}
                  onChange={(e) => setReviewNote(e.target.value)}
                  placeholder="填写平仓原因、止盈止损纪律与复盘总结..."
                  className="mt-1 w-full resize-none rounded border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
                />
              </div>
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={onCloseDialog}
                  className="rounded border border-hairline bg-subtle px-3 py-1.5 text-ink2 hover:text-ink1"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded bg-optic px-3 py-1.5 font-semibold text-slate-950 hover:opacity-90 disabled:opacity-50"
                >
                  {busy ? "提交中..." : "确认平仓"}
                </button>
              </div>
            </form>
          )}

          {mode === "review" && (
            <form onSubmit={handleSaveReview} className="mt-3 space-y-3">
              <div>
                <label className="text-[11px] text-ink2">复盘笔记</label>
                <textarea
                  rows={4}
                  value={reviewNote}
                  onChange={(e) => setReviewNote(e.target.value)}
                  placeholder="填写持仓跟踪或平仓后复盘反思..."
                  className="mt-1 w-full resize-none rounded border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
                />
              </div>
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={onCloseDialog}
                  className="rounded border border-hairline bg-subtle px-3 py-1.5 text-ink2 hover:text-ink1"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded bg-optic px-3 py-1.5 font-semibold text-slate-950 hover:opacity-90 disabled:opacity-50"
                >
                  {busy ? "保存中..." : "保存复盘"}
                </button>
              </div>
            </form>
          )}

          {mode === "delete" && (
            <div className="mt-3 space-y-3">
              <p className="text-[11.5px] text-ink2">
                删除后将从模拟账本中永久移除该条记录，并重新计算持仓汇总风险敞口，确认继续吗？
              </p>
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={onCloseDialog}
                  className="rounded border border-hairline bg-subtle px-3 py-1.5 text-ink2 hover:text-ink1"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleConfirmDelete()}
                  className="rounded bg-up px-3 py-1.5 font-semibold text-white hover:opacity-90 disabled:opacity-50"
                >
                  {busy ? "删除中..." : "确认删除"}
                </button>
              </div>
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
