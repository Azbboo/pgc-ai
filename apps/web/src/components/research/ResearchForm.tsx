"use client";
import { type FormEvent, useState } from "react";
import { Check, LockKeyhole } from "lucide-react";
import { canReference } from "@/lib/researchSource";
import type { ResearchHorizon } from "@/lib/researchNotesApi";
import { useResearchDraft, useResearchDrafts } from "@/stores/researchDrafts";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { draftKey, horizons, periods } from "./notebookModel";
import { EventSource } from "./ThesisVersions";

const field =
  "mt-1 block w-full rounded-[4px] border border-hairline bg-rail px-2 py-1.5 text-xs leading-5 text-ink1 placeholder:text-ink2 focus:border-optic focus:outline-none [[data-optic=daylight]_&]:bg-rail";
export const researchPrimary =
  "inline-flex min-h-9 items-center justify-center gap-2 rounded-[5px] bg-optic px-3 text-xs font-semibold text-[var(--control-ink)] hover:brightness-105 disabled:opacity-50";

export function ResearchForm({
  symbol,
  horizon,
  keepPeriod,
  choosePeriod,
  common,
  makeCommon,
  evidence,
  sourceEvidence,
  busy,
  onSubmit,
}: {
  keepPeriod: () => void;
  choosePeriod?: (period: ResearchHorizon) => void;
  common?: ResearchHorizon;
  makeCommon?: () => void;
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
  const importAnswer = () => {
    if (!answer) return;
    const thesis = [draft.thesis, answer.content.trim()].filter(Boolean).join("\n");
    if (thesis.length > 2000) {
      setLimitMessage("合并后超过 2000 字，请精简判断或手动摘录。");
      return;
    }
    update(key, { thesis });
    setLimitMessage("");
  };
  const block = "space-y-2 rounded-md border border-hairline bg-panel p-3";
  const cited = answer && "副驾驶观点 · " + answer.ts + "（待核验）\n" + answer.content;
  return (
    <form onFocusCapture={keepPeriod} onSubmit={onSubmit}>
      <fieldset disabled={busy} className="min-w-0 space-y-2 text-xs">
        <section className={block} aria-label="一句话核心逻辑">
          <header className="flex flex-wrap items-center justify-between gap-1">
            <h3 className="font-semibold">一句话核心逻辑</h3>
            {answer && (
              <button type="button" onClick={importAnswer}
                disabled={draft.thesis.includes(answer.content.trim())}
                className="text-[11px] text-optic hover:underline disabled:text-ink2">
                导入副驾驶最近结论
              </button>
            )}
          </header>
          <input name="title" aria-label="研究标题" placeholder="标题，例如放量突破后能否站稳"
            value={draft.title} onChange={(e) => update(key, { title: e.target.value })}
            required maxLength={80} className={field} />
          <textarea name="thesis" aria-label="我的判断" placeholder="我看好或看空它的关键理由是什么？"
            value={draft.thesis} onChange={(e) => update(key, { thesis: e.target.value })}
            rows={2} required maxLength={2000} className={field} />
        </section>
        {limitMessage && <p role="status" className="px-2 text-gold">{limitMessage}</p>}
        <section className={block + " border-l-2 border-l-gold"} aria-label="必须认错的失效位">
          <header className="flex flex-wrap items-center justify-between gap-1">
            <h3 className="font-semibold text-gold">必须认错的失效位</h3>
            <label className="flex items-center gap-1 text-[11px] text-ink2">
              复核日期
              <input name="deadline" type="date" value={draft.deadline}
                onChange={(e) => update(key, { deadline: e.target.value })}
                className="font-mono-num min-w-0 rounded-[4px] border border-hairline bg-rail px-1 py-0.5 text-ink1" />
            </label>
          </header>
          <label className="block text-ink2">
            什么情况会推翻判断
            <textarea name="counter" rows={2} maxLength={2000} className={field}
              placeholder="例如收盘跌破前低，或订单增长未兑现"
              value={draft.counter} onChange={(e) => update(key, { counter: e.target.value })} />
          </label>
          <textarea name="opposing" aria-label="已知反证" rows={1} maxLength={2000} className={field}
            placeholder="已知反证（可选）" value={draft.opposing ?? ""}
            onChange={(e) => update(key, { opposing: e.target.value })} />
        </section>
        <section className={block} aria-label="引用依据与保存">
          <header className="flex flex-wrap items-center gap-2">
            <h3 className="mr-auto font-semibold">引用依据与保存</h3>
            <button type="button" className="desk-button !text-[11px]" disabled={!evidence || draft.evidence.includes(evidence)}
              onClick={() => append(evidence)}>引用行情</button>
            {cited && <button type="button" className="desk-button !text-[11px]"
              disabled={draft.evidence.includes(cited)} onClick={() => append(cited)}>引用最近回答</button>}
          </header>
          {sourceEvidence && (
            <div className="flex items-start gap-2 rounded-[4px] bg-subtle p-2 text-ink2">
              <p className="min-w-0 flex-1 break-words leading-5">{sourceEvidence}</p>
              <button type="button" className="text-optic disabled:text-ink2" disabled={draft.evidence.includes(sourceEvidence)}
                onClick={() => append(sourceEvidence)}>
                {draft.evidence.includes(sourceEvidence) ? "已引用来源" : "引用带入线索"}
              </button>
            </div>
          )}
          {draft.sources?.map((s) => (
            <details key={s.id} className="rounded-[4px] border border-hairline">
              <summary className="cursor-pointer truncate px-2 py-1 text-optic" title={s.title}>{s.kind} · {s.title}</summary>
              <EventSource item={s} onRemove={() => update(key, { sources: draft.sources?.filter((v) => v.id !== s.id) })} />
            </details>
          ))}
          <textarea aria-label="研究依据" id="research-evidence" name="evidence" className={field}
            value={draft.evidence} onChange={(e) => setSource(e.target.value)} maxLength={2000} rows={2}
            placeholder="补充来源、交易日或关键数据" />
          {choosePeriod && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-ink2">研究周期</span>
              <div role="group" aria-label="研究周期" className="flex rounded-[4px] border border-hairline">
                {horizons.map((h) => (
                  <button type="button" key={h} aria-pressed={h === horizon} onClick={() => choosePeriod(h)}
                    className="px-2 py-1 text-ink2 hover:text-ink1 aria-pressed:bg-optic/10 aria-pressed:text-optic">
                    {periods[h]}
                  </button>
                ))}
              </div>
              {common === horizon ? <span className="text-ink2">常用</span> : makeCommon && (
                <button className="text-optic" type="button" onClick={makeCommon}>设为常用</button>
              )}
            </div>
          )}
          <footer className="flex items-center justify-between gap-2 border-t border-hairline pt-2">
            <span className="flex items-center gap-1 text-ink2" title="切换股票时保留草稿，刷新或退出后清除">
              <LockKeyhole size={13} />仅自己可见
            </span>
            <button type="submit" className={researchPrimary} disabled={busy}>
              <Check size={14} />{busy ? "保存中…" : "保存研究档案"}
            </button>
          </footer>
        </section>
      </fieldset>
    </form>
  );
}
