"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { editHabit } from "./advisorWrites";

export function AdvisorHabitEditor({ removeId }: { removeId?: string }) {
  const client = useQueryClient();
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  async function submit() {
    if (busy || hidden || (!removeId && !text.trim())) return;
    setBusy(true);
    try {
      await editHabit(
        client,
        removeId || { title: text.trim().slice(0, 32), lesson_text: text.trim(), lesson_type: "PREFERENCE" }
      );
      setText("");
      setOpen(false);
    } catch {
      useTerminalStore.getState().pushToast({ title: "记忆未更新，请核对内容后重试", tone: "warn" });
    } finally {
      setBusy(false);
    }
  }
  if (hidden) return null;
  if (!open)
    return (
      <button type="button" className="desk-button" onClick={() => setOpen(true)}>
        {removeId ? "删除" : "+ 新增交易习惯"}
      </button>
    );
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-ink1">
      {!removeId && (
        <textarea
          value={text}
          aria-label="我的交易习惯"
          maxLength={500}
          rows={2}
          className="w-full rounded border border-hairline bg-panel p-2"
          onChange={(e) => setText(e.target.value)}
          placeholder="例如，我只做缩量回踩"
        />
      )}
      <button
        type="button"
        className="desk-button"
        disabled={busy || (!removeId && !text.trim())}
        onClick={() => void submit()}
      >
        {removeId ? "确认删除" : "确认记住"}
      </button>
      <button type="button" disabled={busy} onClick={() => setOpen(false)}>
        取消
      </button>
    </div>
  );
}
