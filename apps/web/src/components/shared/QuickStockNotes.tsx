"use client";

import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ChevronDown, NotebookPen, Plus } from "lucide-react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { notebookQueryKey, useNotebook } from "@/hooks/useNotebook";
import { isReadOnlySession } from "@/lib/authSession";
import { checkTime } from "@/lib/noteHelpers";
import { researchNotesApi } from "@/lib/researchNotesApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

interface QuickStockNotesProps {
  symbol: string;
  name?: string;
  collapsible?: boolean;
  defaultOpen?: boolean;
}

export function QuickStockNotes({
  symbol,
  name,
  collapsible = false,
  defaultOpen = false,
}: QuickStockNotesProps) {
  const clean = symbol.trim().toUpperCase();
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();
  const client = useQueryClient();
  const notebook = useNotebook();

  const [open, setOpen] = useState(defaultOpen || !collapsible);
  const [thesis, setThesis] = useState("");
  const [counter, setCounter] = useState("");
  const [saving, setSaving] = useState(false);

  if (hidden || !clean) return null;

  const signedIn = Boolean(owner && token && !isReadOnlySession(owner, token));
  const notes = (notebook.data?.notes ?? []).filter((n) => n.symbol.toUpperCase() === clean);

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!signedIn || !token) {
      openGuestAuthGate("登录后可保存个股快捷便签");
      return;
    }
    const text = thesis.trim();
    if (!text || saving) return;
    const title = (text.split(/\n/)[0] ?? text).slice(0, 48);
    setSaving(true);
    try {
      const updated = await researchNotesApi.create(token, {
        symbol: clean,
        horizon: "general",
        title,
        thesis: text.slice(0, 2000),
        counter: counter.trim().slice(0, 500),
        evidence: "",
        deadline: null,
      });
      if (useAuthStore.getState().accessToken === token) {
        const key = notebookQueryKey(owner);
        client.setQueryData(key, updated);
        void client.invalidateQueries({ queryKey: key });
      }
      setThesis("");
      setCounter("");
      pushToast({ title: `已保存 ${name || clean.slice(0, 6)} 便签`, tone: "success" });
    } catch {
      pushToast({ title: "便签保存失败，请稍后重试", tone: "danger" });
    } finally {
      setSaving(false);
    }
  }

  const body = (
    <div className="space-y-2.5 p-2.5 text-xs">
      <form onSubmit={(e) => void handleSave(e)} className="space-y-1.5">
        <textarea
          aria-label="个股快捷便签内容"
          rows={2}
          maxLength={2000}
          disabled={saving}
          value={thesis}
          onChange={(e) => setThesis(e.target.value)}
          placeholder={
            signedIn
              ? `速记 ${name || clean.slice(0, 6)} 盘面逻辑、关键承接或观察要点…`
              : "登录后可记录并回看当前个股便签"
          }
          className="block w-full resize-none rounded-subtle border border-hairline bg-rail px-2.5 py-1.5 text-xs leading-5 text-ink1 placeholder:text-ink2 focus:border-optic focus:outline-none"
        />
        <div className="flex items-center gap-1.5">
          <input
            type="text"
            aria-label="失效条件（可选）"
            maxLength={200}
            disabled={saving}
            value={counter}
            onChange={(e) => setCounter(e.target.value)}
            placeholder="失效/防守条件（可选）"
            className="min-w-0 flex-1 rounded-subtle border border-hairline bg-rail px-2 py-1 text-[11px] text-ink1 placeholder:text-ink2 focus:border-optic focus:outline-none"
          />
          <button
            type="submit"
            disabled={saving || (signedIn && !thesis.trim())}
            className="inline-flex h-7 shrink-0 items-center gap-1 rounded-subtle bg-optic px-2.5 text-[11px] font-semibold text-[var(--control-ink)] hover:brightness-105 disabled:opacity-45"
          >
            <Plus size={12} />
            {saving ? "保存中…" : signedIn ? "记一条" : "登录记一条"}
          </button>
        </div>
      </form>

      {notebook.isError && signedIn && (
        <div role="status" className="flex items-center justify-between text-[11px] text-gold">
          <span>便签加载失败</span>
          <button type="button" className="text-optic hover:underline" onClick={() => void notebook.refetch()}>
            重试
          </button>
        </div>
      )}

      {notes.length === 0 ? (
        <p className="py-1 text-center text-[11px] text-ink2">
          {signedIn ? (notebook.isPending ? "正在读取历史便签…" : "该股暂无历史便签") : "登录后自动同步历史便签"}
        </p>
      ) : (
        <div className="max-h-48 space-y-1.5 overflow-y-auto pr-0.5">
          {notes.slice(0, 12).map((note) => (
            <article key={note.id} className="space-y-1 rounded-subtle border border-hairline bg-subtle/60 p-2">
              <div className="flex items-center justify-between gap-2 text-[11px]">
                <strong className="truncate font-semibold text-ink1">{note.title}</strong>
                <time className="font-mono-num shrink-0 text-[10px] text-ink2">
                  {checkTime(note.updated_at ?? note.created_at).slice(5)}
                </time>
              </div>
              {note.thesis && note.thesis !== note.title && (
                <p className="whitespace-pre-wrap break-words text-[11px] leading-relaxed text-ink2">
                  {note.thesis}
                </p>
              )}
              {note.counter && (
                <p className="break-words text-[11px] text-gold">失效条件：{note.counter}</p>
              )}
            </article>
          ))}
        </div>
      )}
    </div>
  );

  if (!collapsible) {
    return (
      <section aria-label="个股快捷便签" className="rounded-subtle border border-hairline bg-panel">
        <header className="flex items-center justify-between border-b border-hairline px-2.5 py-1.5 text-xs">
          <span className="inline-flex items-center gap-1.5 font-semibold text-ink1">
            <NotebookPen size={13} className="text-optic" />
            个股快捷便签
          </span>
          <span className="font-mono-num text-[11px] text-ink2">{notes.length} 条</span>
        </header>
        {body}
      </section>
    );
  }

  return (
    <section aria-label="个股快捷便签" className="shrink-0 border-b border-hairline bg-rail/45">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex h-8 w-full items-center justify-between gap-2 px-3 text-xs hover:bg-subtle"
      >
        <span className="inline-flex items-center gap-1.5 font-medium text-ink1">
          <NotebookPen size={13} className="text-optic" />
          个股便签
          <span className="font-mono-num rounded-subtle bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
            {notes.length}
          </span>
        </span>
        <span className="inline-flex items-center gap-1 text-[11px] text-optic">
          {open ? "收起" : "速记 / 历史"}
          <ChevronDown size={13} className={open ? "rotate-180 transition-transform" : "transition-transform"} />
        </span>
      </button>
      {open && <div className="border-t border-hairline bg-panel">{body}</div>}
    </section>
  );
}
