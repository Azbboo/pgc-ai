"use client";

import * as Dialog from "@/components/shared/ControlledDialog";
import { useState } from "react";
import { ArrowRight, Check } from "lucide-react";
import { compareScenario, formatWeight } from "@/lib/riskScenario";
import { fmtPrice } from "@/lib/formatters";
import type { PositionSlot } from "@/types/terminal";

type Props = {
  slots: PositionSlot[];
  next?: { name: string; entry: number; stop?: number; target?: number; weight?: number };
  saving: boolean;
  stale?: boolean;
  comparison?: { slots: PositionSlot[]; limit?: number };
  onCancel: () => void;
  onConfirm: (slot: PositionSlot) => void;
};

/** Values are a snapshot of what the user saw when they opened the dialog. */
export function SlotChangeDialog({ slots, next, saving, stale, comparison, onCancel, onConfirm }: Props) {
  const [picked, setPicked] = useState<PositionSlot | null>(slots.length === 1 ? slots[0] : null);
  const [accepted, setAccepted] = useState(false);
  const compare =
    next?.weight != null && comparison && picked
      ? compareScenario(next.weight, comparison.limit, comparison.slots, picked.slot_idx)
      : null;
  const empty = !!next && slots.length === 1 && !slots[0].symbol;
  const action = !next ? "清空" : empty ? "写入" : slots.length > 1 ? "替换" : "更新";
  return (
    <Dialog.Root
      open
      onOpenChange={(open) => {
        if (!open && !saving) onCancel();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[140] bg-black/55 backdrop-blur-sm" />
        <Dialog.Content className="glass-surface pgc-pop-in fixed left-1/2 top-1/2 z-[141] max-h-[90dvh] w-[min(390px,92vw)] -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-card p-5 text-sm text-ink1 shadow-2xl">
          <Dialog.Title className="font-semibold">
            {slots.length > 1 ? "五格已满，选择要替换的计划" : action + "盯盘计划"}
          </Dialog.Title>
          <Dialog.Description className="mt-1.5 text-xs leading-relaxed text-ink2">
            {empty
              ? "确认后保存在空位，不会产生委托或自动设置提醒。"
              : next
                ? "原计划的价位与备注将被覆盖，已设置的提醒请单独核对。"
                : "只清除本格计划。已保存的提醒与复盘记录会保留。"}
          </Dialog.Description>
          <div className="my-4 space-y-1.5">
            {slots.map((slot) => {
              const selected = picked?.slot_idx === slot.slot_idx;
              return (
                <button
                  key={slot.slot_idx}
                  type="button"
                  aria-pressed={selected}
                  className={
                    "flex w-full items-center gap-2 rounded-subtle p-3 text-left " +
                    (selected ? "bg-optic/15 text-optic" : "bg-subtle hover:bg-optic/10")
                  }
                  onClick={() => {
                    setAccepted(false);
                    setPicked(slot);
                  }}
                  disabled={saving || stale}
                >
                  <span className="font-mono-num text-xs">{slot.slot_idx + 1}</span>
                  <span className="flex-1">{slot.name || slot.symbol || "空位"}</span>
                  <span className="font-mono-num text-xs">{slot.symbol ? fmtPrice(slot.trig) : "—"}</span>
                  <Check aria-hidden className={selected ? "size-4" : "invisible size-4"} />
                </button>
              );
            })}
            {next && (
              <div className="flex items-center gap-2 px-3 py-2 font-medium">
                <ArrowRight className="size-4 text-optic" />
                <span className="flex-1">{next.name}</span>
                <span className="font-mono-num">{fmtPrice(next.entry)}</span>
              </div>
            )}
            {next?.stop != null && next.target != null && (
              <div className="flex flex-wrap justify-between gap-2 rounded-xl bg-subtle p-3 text-xs text-ink2">
                <span>
                  防守 <b className="font-mono-num text-down">{fmtPrice(next.stop)}</b>
                </span>
                <span>
                  目标 <b className="font-mono-num text-up">{fmtPrice(next.target)}</b>
                </span>
                {next.weight != null && (
                  <span>
                    试算仓位 <b className="font-mono-num text-ink1">{formatWeight(next.weight)}</b>
                  </span>
                )}
              </div>
            )}
          </div>
          {stale ? (
            <p role="alert" className="mb-4 rounded-subtle bg-gold/10 p-3 text-xs leading-5 text-gold">
              价位、计划或个人设置已变化，请取消后重新核对。
            </p>
          ) : (
            compare && (
              <div className="mb-4 grid gap-2 text-xs leading-5 text-ink2">
                <p>
                  五格计划合计 <b className="font-mono-num text-ink1">{formatWeight(compare.total)}</b>
                  {comparison?.limit != null && (
                    <>
                      {" "}
                      · 单只上限 <b className="font-mono-num text-ink1">{comparison.limit}%</b>
                    </>
                  )}
                </p>
                {compare.warning && (
                  <label className="flex items-start gap-2 rounded-subtle bg-gold/10 p-3 text-ink1">
                    <input
                      type="checkbox"
                      checked={accepted}
                      disabled={saving}
                      aria-label="已核对仓位差异"
                      className="mt-0.5 size-4 shrink-0 accent-[var(--optic)]"
                      onChange={(e) => setAccepted(e.target.checked)}
                    />
                    <span>
                      <b className="block text-gold">{compare.warning}</b>我已核对差异，仍保存这份试算计划。
                    </span>
                  </label>
                )}
              </div>
            )
          )}
          <div className="flex justify-end gap-2">
            <Dialog.Close className="rounded-xl px-4 py-2 text-ink2 hover:bg-subtle" disabled={saving}>
              取消
            </Dialog.Close>
            <button
              type="button"
              disabled={!picked || saving || stale || (!!compare?.warning && !accepted)}
              onClick={() => picked && onConfirm(picked)}
              className="rounded-[5px] bg-optic px-4 py-2 font-semibold text-[var(--control-ink)] disabled:opacity-40"
            >
              {saving ? "保存中…" : "确认" + action}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
