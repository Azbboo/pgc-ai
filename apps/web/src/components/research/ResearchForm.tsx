"use client";
import { type FormEvent, useState } from "react";
import { Check, LockKeyhole } from "lucide-react";
import { canReference } from "@/lib/researchSource";
import type { ResearchHorizon } from "@/lib/researchNotesApi";
import { useResearchDraft, useResearchDrafts } from "@/stores/researchDrafts";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { draftKey } from "./notebookModel";
import { EventSource } from "./ThesisVersions";

const field =
  "mt-1.5 block w-full rounded-[5px] border border-line-strong bg-app/75 px-3 py-2 text-[13px] text-ink1 placeholder:text-ink2/70 focus:border-optic focus:outline-none [[data-optic=daylight]_&]:bg-rail";
export const researchPrimary =
  "inline-flex min-h-9 items-center justify-center gap-2 rounded-[5px] bg-optic px-3 text-xs font-semibold text-[var(--control-ink)] hover:brightness-105 disabled:opacity-50";

export function ResearchForm({
  symbol,
  horizon,
  keepPeriod,
  evidence,
  sourceEvidence,
  busy,
  onSubmit,
}: {
  keepPeriod: () => void;
  horizon: ResearchHorizon;
  sourceEvidence?: string;
  symbol: string;
  evidence: string;
  busy: boolean;
  onSubmit: (e: FormEvent<HTMLFormElement>) => void;
}) {
  const answer = useTerminalStore((s) =>
    s.agentMessages.findLast((m) => m.symbol === symbol && m.role === "assistant" && m.content && canReference(m))
  );
  const key = draftKey(symbol, horizon);
  const draft = useResearchDraft(key);
  const update = useResearchDrafts((s) => s.update);

  const [limitMessage, setLimitMessage] = useState("");
  const setSource = (evidence: string) => {
    setLimitMessage("");
    update(key, { evidence });
  };
  const append = (source: string) => {
    const text = [draft.evidence, source].filter(Boolean).join("\n");
    if (text.length > 2000) {
      setLimitMessage("本次引用会超过 2000 字，请精简已有内容或手动摘录。");
      return;
    }
    setSource(text);
  };
  return (
    <form onFocusCapture={keepPeriod} onSubmit={onSubmit}>
      <fieldset disabled={busy} className="min-w-0 space-y-3.5">
        {sourceEvidence && (
          <div className="rounded-[5px] bg-subtle p-3 text-ink2">
            <p className="break-words leading-5">{sourceEvidence}</p>
            <button
              className="mt-1 text-optic disabled:text-ink2"
              type="button"
              disabled={draft.evidence.includes(sourceEvidence)}
              onClick={() => append(sourceEvidence)}
            >
              {draft.evidence.includes(sourceEvidence) ? "已引用来源" : "引用带入线索"}
            </button>
          </div>
        )}
        <label className="block font-medium">
          研究标题
          <input
            name="title"
            value={draft.title}
            onChange={(e) => update(key, { title: e.target.value })}
            className={field}
            required
            maxLength={80}
            placeholder="例如，放量突破能否延续"
          />
        </label>
        <label className="block font-medium">
          我的判断
          <textarea
            name="thesis"
            value={draft.thesis}
            onChange={(e) => update(key, { thesis: e.target.value })}
            rows={3}
            className={field}
            required
            maxLength={2000}
            placeholder="写下逻辑、预期和待验证的问题"
          />
        </label>
        <div className="space-y-3 rounded-[var(--subtle-radius)] border border-l-2 border-gold/25 border-l-gold bg-gold/[0.035] p-3">
          <p className="text-xs font-semibold text-gold">证伪校验 · 先写反证与失效条件</p>
          <label className="block font-medium">
            已知反证
            <textarea
              name="opposing"
              value={draft.opposing ?? ""}
              onChange={(e) => update(key, { opposing: e.target.value })}
              rows={2}
              maxLength={2000}
              className={field}
              placeholder="与判断矛盾的事实或数据"
            />
          </label>
          <label className="block font-medium">
            什么情况会推翻判断
            <textarea
              name="counter"
              value={draft.counter}
              onChange={(e) => update(key, { counter: e.target.value })}
              rows={2}
              maxLength={2000}
              className={field}
              placeholder="可观察的反例或失效条件"
            />
          </label>
        </div>
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <label className="mr-auto font-medium" htmlFor="research-evidence">
              研究依据
            </label>
            <button type="button" className="text-optic disabled:text-ink2" disabled={!evidence} onClick={() => append(evidence)}>
              引用行情
            </button>
            {answer && (
              <button
                type="button"
                className="text-optic"
                onClick={() => append("副驾驶观点 · " + answer.ts + "（待核验）\n" + answer.content)}
              >
                引用最近回答
              </button>
            )}
          </div>
          {limitMessage && (
            <p role="status" className="mt-1 text-gold">
              {limitMessage}
            </p>
          )}
          <textarea
            id="research-evidence"
            className={field}
            value={draft.evidence}
            onChange={(e) => setSource(e.target.value)}
            name="evidence"
            maxLength={2000}
            rows={3}
            placeholder="记录来源、交易日和口径"
          />
        </div>
        {draft.sources?.map((s) => (
          <EventSource
            key={s.id}
            item={s}
            onRemove={() => update(key, { sources: draft.sources?.filter((v) => v.id !== s.id) })}
          />
        ))}
        <label className="block font-medium">
          复核日期（可选）
          <input
            name="deadline"
            value={draft.deadline}
            onChange={(e) => update(key, { deadline: e.target.value })}
            type="date"
            className={field + " font-mono-num"}
          />
        </label>
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-1 text-ink2" title="切换股票时保留草稿，刷新或退出后清除">
            <LockKeyhole size={13} />
            仅自己可见
          </span>
          <button type="submit" className={researchPrimary} disabled={busy}>
            <Check size={14} />
            {busy ? "保存中…" : "保存研究档案"}
          </button>
        </div>
      </fieldset>
    </form>
  );
}
