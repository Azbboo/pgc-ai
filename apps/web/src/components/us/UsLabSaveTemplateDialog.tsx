"use client";

import { useEffect, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { X } from "lucide-react";

interface UsLabSaveTemplateDialogProps {
  mode: "save" | "delete" | null;
  defaultName: string;
  targetTemplateName?: string;
  busy: boolean;
  onClose: () => void;
  onSave: (name: string, notes: string) => Promise<void> | void;
  onDelete: () => Promise<void> | void;
}

export function UsLabSaveTemplateDialog({
  mode,
  defaultName,
  targetTemplateName,
  busy,
  onClose,
  onSave,
  onDelete,
}: UsLabSaveTemplateDialogProps) {
  const [name, setName] = useState(defaultName);
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (mode === "save") {
      setName(defaultName);
      setNotes("");
    }
  }, [mode, defaultName]);

  return (
    <Dialog.Root open={mode !== null} onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-24 z-50 w-[92vw] max-w-md -translate-x-1/2 rounded-card border border-hairline bg-panel p-4 text-xs shadow-2xl outline-none">
          <div className="flex items-center justify-between border-b border-hairline pb-2.5">
            <Dialog.Title className="text-sm font-bold text-ink1">
              {mode === "save" ? "保存期权策略模板" : "确认删除策略模板"}
            </Dialog.Title>
            <Dialog.Close className="rounded-subtle p-1 text-ink2 hover:text-ink1">
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          {mode === "save" ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void onSave(name.trim(), notes.trim());
              }}
              className="mt-3 space-y-3"
            >
              <div>
                <label className="text-[11px] text-ink2">策略模板名称</label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="例如：NVDA 牛市看涨价差"
                  className="mt-1 w-full rounded-subtle border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
                />
              </div>
              <div>
                <label className="text-[11px] text-ink2">策略备注（可选）</label>
                <textarea
                  rows={2}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="记录适用行情周期、波动率条件或风控边界..."
                  className="mt-1 w-full resize-none rounded-subtle border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
                />
              </div>
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-subtle border border-hairline bg-subtle px-3 py-1.5 text-ink2 hover:text-ink1"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={busy || !name.trim()}
                  className="rounded-subtle bg-optic px-3 py-1.5 font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
                >
                  {busy ? "保存中..." : "确认保存"}
                </button>
              </div>
            </form>
          ) : (
            <div className="mt-3 space-y-3">
              <p className="text-[12px] text-ink2">
                确认删除已保存策略模板 <b className="text-ink1">{targetTemplateName || "--"}</b> 吗？
              </p>
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-subtle border border-hairline bg-subtle px-3 py-1.5 text-ink2 hover:text-ink1"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void onDelete()}
                  className="rounded-subtle bg-up px-3 py-1.5 font-semibold text-white hover:opacity-90 disabled:opacity-50"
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
