"use client";

import { InfoTip } from "@/components/shared/InfoTip";

import { useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { SlotPlan, openSandbox } from "./SlotPlan";
import css from "./SlotPlan.module.css";
import { usePlans } from "@/components/trade/usePlans";
import { Calculator, ShieldAlert, X } from "lucide-react";
import { SlotChangeDialog } from "@/components/shared/SlotChangeDialog";
import { editBook, receiveChange, slotIdentity } from "@/lib/bookEdits";
import { api } from "@/lib/api";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type { PositionSlot } from "@/types/terminal";

export function PositionSlotTracker() {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  if (hidden) return <p className="p-3 text-xs text-ink2">已隐藏核心计划</p>;
  return <MemberPlans key={owner} />;
}

function MemberPlans() {
  const slots = useTerminalStore((s) => s.slots);
  const entries = usePlans(
    false,
    slots.some((s) => !!s.symbol),
    true
  );
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [saving, setSaving] = useState(false);
  const [settleSlot, setSettleSlot] = useState<PositionSlot | null>(null);
  const [settleMode, setSettleMode] = useState<"A_CORE_PULLBACK" | "B_CHASE_LAGGARD">("A_CORE_PULLBACK");
  const [entryPx, setEntryPx] = useState("");
  const [exitPx, setExitPx] = useState("");
  const [settleNote, setSettleNote] = useState("");

  const [clearing, setClearing] = useState<PositionSlot | null>(null);

  const handleClearSlot = async (slot: PositionSlot) => {
    const slotIdx = slot.slot_idx;
    if (!accessToken) {
      redirectToLogin("登录后可编辑和保存你的五格盯盘计划");
      return;
    }
    if (!slot.symbol || saving) return;
    setSaving(true);
    try {
      if (
        !(await editBook(accessToken, {
          kind: "slot",
          index: slotIdx,
          ...slotIdentity(slot),
          value: null,
        }))
      )
        return;
      pushToast({ title: `已清空盯盘计划 ${slotIdx + 1}`, tone: "info" });
    } catch (err) {
      if (accessToken === useAuthStore.getState().accessToken)
        pushToast({
          title: "清空失败",
          description: err instanceof Error ? err.message : undefined,
          tone: "danger",
        });
    } finally {
      setClearing(null);
      setSaving(false);
    }
  };

  const openSettleModal = (slot: PositionSlot) => {
    setSettleSlot(slot);
    setSettleMode("A_CORE_PULLBACK");
    setEntryPx("");
    setExitPx("");
    setSettleNote("");
  };

  const submitConvert = async () => {
    if (!settleSlot || saving) return;
    if (![entryPx, exitPx].every((p) => Number.isFinite(Number(p)) && Number(p) > 0)) {
      pushToast({ title: "请手动填写有效的买入价和卖出价", tone: "warn" });
      return;
    }
    if (!accessToken) {
      setSettleSlot(null);
      redirectToLogin("登录后可结算盯盘计划并写入交易纠偏账本");
      return;
    }
    setSaving(true);
    try {
      const updated = await api.convertSlotToLog(accessToken, settleSlot.slot_idx, {
        ...slotIdentity(settleSlot),
        mode: settleMode,
        entry_price: Number(entryPx),
        exit_price: Number(exitPx),
        note: settleNote,
        clear_slot: false,
      });
      if (!receiveChange(accessToken, updated)) return;
      setSettleSlot(null);
      pushToast({ title: "已加入行为复盘，原计划已保留", tone: "success" });
    } catch {
      if (accessToken === useAuthStore.getState().accessToken)
        pushToast({ title: "结算失败", description: "未能记录，请重新核对计划与价格", tone: "danger" });
    } finally {
      setSaving(false);
    }
  };

  const active = slots.filter((s) => s.symbol);
  return (
    <div className={css.list + " text-xs"}>
      {active.map((slot) => (
        <SlotPlan
          key={[slot.slot_idx, slot.symbol, slot.locked_at].join("/")}
          slot={slot}
          entries={entries}
          settle={() => openSettleModal(slot)}
          clear={() => setClearing(slot)}
        />
      ))}
      {active.length < 5 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-card bg-subtle/50 p-4">
          <div className="min-w-0">
            <span className="flex items-center gap-2 font-semibold text-ink1">
              <span className="flex gap-1" aria-hidden>
                {Array.from({ length: 5 }, (_, i) => (
                  <span
                    key={i}
                    className={"h-2 w-2 rounded-full " + (i < active.length ? "bg-optic" : "bg-ink2/30")}
                  />
                ))}
              </span>
              {active.length ? "还可跟踪 " + (5 - active.length) + " 只" : "选择第一只重点跟踪的股票"}
            </span>
            <p className="mt-1 text-ink2">在主图试算价位和仓位，确认后写入核心计划。</p>
          </div>
          <button
            type="button"
            className="desk-button gap-1 !bg-optic/10 !text-optic"
            onClick={() => openSandbox()}
          >
            <Calculator size={14} />
            去看盘试算
          </button>
        </div>
      )}

      {/* Settlement Dialog */}
      {clearing && (
        <SlotChangeDialog
          slots={[clearing]}
          saving={saving}
          onCancel={() => setClearing(null)}
          onConfirm={handleClearSlot}
        />
      )}
      <Dialog.Root
        open={settleSlot !== null}
        onOpenChange={(open) => !open && !saving && setSettleSlot(null)}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/65 backdrop-blur-sm" />
          <Dialog.Content className="desk-scroll fixed left-1/2 top-1/2 z-[121] max-h-[92dvh] w-[94vw] max-w-md -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-card bg-panel p-4 shadow-2xl outline-none">
            <div className="flex items-center justify-between gap-2">
              <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
                <ShieldAlert className="h-4 w-4 text-optic" />
                记录行为复盘
              </Dialog.Title>
              <InfoTip label="行为复盘说明" content="仅比较交易行为，保留原盯盘计划。实际持仓需在「我的交易」单独记账。" />
              <Dialog.Close
                disabled={saving}
                aria-label="关闭复盘"
                className="ml-auto rounded-subtle p-2 text-ink2 hover:text-ink1"
              >
                <X className="h-4 w-4" />
              </Dialog.Close>
            </div>
            <Dialog.Description className="sr-only">行为复盘保留原计划，不计入实际持仓。</Dialog.Description>
            {settleSlot && (
              <div className="mt-3 space-y-3 text-xs">
                <div className="subtle-card p-3">
                  <span className="font-bold text-ink1">{settleSlot.name}</span>{" "}
                  <span className="font-mono-num text-ink2">{settleSlot.symbol.split(".")[0]}</span>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setSettleMode("A_CORE_PULLBACK")}
                    className={`rounded-subtle border py-2 text-xs font-semibold ${
                      settleMode === "A_CORE_PULLBACK"
                        ? "border-up/60 bg-up/15 text-up"
                        : "border-hairline bg-subtle text-ink2"
                    }`}
                  >
                    A类 · 核心回踩低吸
                  </button>
                  <button
                    type="button"
                    onClick={() => setSettleMode("B_CHASE_LAGGARD")}
                    className={`rounded-subtle border py-2 text-xs font-semibold ${
                      settleMode === "B_CHASE_LAGGARD"
                        ? "border-down/60 bg-down/15 text-down"
                        : "border-hairline bg-subtle text-ink2"
                    }`}
                  >
                    B类 · 情绪追高后排
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="number"
                    step="0.01"
                    value={entryPx}
                    onChange={(e) => setEntryPx(e.target.value)}
                    aria-label="买入价"
                    placeholder="买入价"
                    className="font-mono-num min-h-10 min-w-0 rounded-subtle bg-subtle px-3 py-1.5 text-xs text-ink1"
                  />
                  <input
                    type="number"
                    step="0.01"
                    value={exitPx}
                    onChange={(e) => setExitPx(e.target.value)}
                    aria-label="卖出价"
                    placeholder="卖出价"
                    className="font-mono-num min-h-10 min-w-0 rounded-subtle bg-subtle px-3 py-1.5 text-xs text-ink1"
                  />
                </div>
                <input
                  value={settleNote}
                  onChange={(e) => setSettleNote(e.target.value)}
                  aria-label="操作备注"
                  placeholder="操作备注"
                  className="w-full rounded-subtle border border-hairline bg-subtle px-3 py-1.5 text-xs text-ink1"
                />
                <button
                  type="button"
                  onClick={submitConvert}
                  disabled={saving}
                  className="w-full rounded-subtle bg-optic py-2 text-xs font-semibold text-[var(--control-ink)]"
                >
                  {saving ? "保存中…" : "保存复盘并更新对比曲线"}
                </button>
              </div>
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
