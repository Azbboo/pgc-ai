"use client";

import { useId, useState } from "react";
import { Search } from "lucide-react";
import type { ResearchNote, ThesisState } from "@/lib/researchNotesApi";
import { EventSource, labels } from "./ThesisVersions";

export type ArchiveFilter = { term: string; state: "all" | ThesisState };
export const noFilter: ArchiveFilter = { term: "", state: "all" };

export function findNotes(notes: ResearchNote[], { term, state }: ArchiveFilter) {
  const words = term.toLowerCase().split(/\s+/).filter(Boolean);
  if (state === "all" && !words.length) return notes;
  return notes.filter((n) => {
    if (state !== "all" && (n.state ?? "new") !== state) return false;
    if (!words.length) return true;
    const text = [
      n.symbol,
      n.current_name,
      n.title,
      n.thesis,
      n.evidence,
      n.counter,
      n.opposing,
      ...(n.sources?.map((e) => e.source + " " + e.title + " " + (e.detail ?? "")) ?? []),
    ]
      .filter(Boolean)
      .join("\n")
      .toLowerCase();
    return words.every((word) => text.includes(word));
  });
}

export function FindArchive({
  value,
  set,
  count,
}: {
  value: ArchiveFilter;
  set: (v: ArchiveFilter) => void;
  count: number;
}) {
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2">
      <label className="flex min-w-0 flex-1 basis-36 items-center gap-2 rounded-lg bg-app px-2 text-ink2 focus-within:ring-1 focus-within:ring-optic">
        <Search size={14} className="shrink-0" />
        <input
          type="search"
          autoComplete="off"
          aria-label="搜索个人档案"
          value={value.term}
          maxLength={120}
          onChange={(e) => set({ ...value, term: e.target.value })}
          placeholder="代码、简称、判断或依据"
          className="min-h-8 min-w-0 flex-1 bg-transparent text-ink1 outline-none"
        />
        <span className="font-mono-num shrink-0" aria-live="polite">
          {count} 份
        </span>
      </label>
      <select
        aria-label="按判断状态筛选"
        className="desk-button bg-subtle"
        value={value.state}
        onChange={(e) => set({ ...value, state: e.target.value as ArchiveFilter["state"] })}
      >
        <option value="all">全部状态</option>
        {Object.entries(labels).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </div>
  );
}

function Paragraph({ text, label }: { text: string; label?: string }) {
  const [full, setFull] = useState(false);
  const id = useId();
  const name = label || "判断";
  const max = label ? 90 : 155;
  const lines = text.split("\n");
  const long = text.length > max || lines.length > 5;
  const preview =
    long && !full
      ? lines
          .slice(0, 5)
          .join("\n")
          .slice(0, max)
          .replace(/[\uD800-\uDBFF]$/, "")
          .trimEnd() + "…"
      : text;
  return (
    <div className={label ? "break-words leading-5 text-ink2" : "break-words text-[13px] leading-6"}>
      {label && <b className="text-gold">{label}　</b>}
      <span id={id} className="whitespace-pre-wrap">
        {preview}
      </span>
      {long && (
        <button
          type="button"
          className="ml-1 text-xs text-optic"
          aria-expanded={full}
          aria-controls={id}
          onClick={() => setFull(!full)}
        >
          {full ? "收起" : "展开"}
          {name}
        </button>
      )}
    </div>
  );
}

export function ArchiveText({ note }: { note: ResearchNote }) {
  return (
    <>
      <Paragraph text={note.thesis} />
      {note.opposing && <Paragraph text={note.opposing} label="已知反证" />}
      {note.counter && <Paragraph text={note.counter} label="失效条件" />}
      {note.sources?.length === 1 ? (
        <EventSource item={note.sources[0]} />
      ) : note.sources?.length ? (
        <details className="space-y-2">
          <summary className="cursor-pointer break-words text-optic">
            查看 {note.sources.length} 条来源 · {note.sources[0].source}
          </summary>
          {note.sources.map((s) => (
            <EventSource key={s.id} item={s} />
          ))}
        </details>
      ) : null}
      {note.evidence && (
        <details>
          <summary className="cursor-pointer text-optic">查看原始依据</summary>
          <p className="mt-2 whitespace-pre-wrap break-words leading-5 text-ink2">{note.evidence}</p>
        </details>
      )}
    </>
  );
}
