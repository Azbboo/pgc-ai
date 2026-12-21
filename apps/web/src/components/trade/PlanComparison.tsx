import { changesBetween, type PreparationNote } from "./planDraft";
import { planTime, type Terms } from "./planModel";

export function PlanComparison({ before, after }: { before: Terms; after: Terms }) {
  const changes = changesBetween(before, after);
  if (!changes.length) return <p className="mb-3 text-ink2">计划条款未变。保存新版本后需重新核验条件。</p>;
  return <section className="mb-3 rounded-card bg-subtle p-3" aria-label="条款变化">
    <h3 className="mb-2 font-semibold">本次调整　{changes.length} 项</h3>
    <div className="grid grid-cols-2 gap-x-3 text-ink2"><span>原版本</span><span className="text-optic">待确认</span></div>
    {changes.map(row => <div key={row.label} className="mt-2">
      <p className="font-medium">{row.label}</p>
      <div className="font-mono-num grid grid-cols-2 gap-x-3 whitespace-pre-line [overflow-wrap:anywhere]">
        <p className="text-ink2">{row.before || "未设"}</p>
        <p className="text-optic">{row.after || "已移除"}</p>
      </div>
    </div>)}
    <p className="mt-2 text-ink2">新版本需重新核验条件，已设置的提醒保留原值。</p>
  </section>;
}

export function PreparationEvidence({ note }: { note: PreparationNote }) {
  return <details className="mb-3 rounded-subtle bg-optic/[.06] px-3 py-2">
    <summary className="cursor-pointer text-optic">尾盘检查 · <time className="font-mono-num">{note.target}</time> 预案依据</summary>
    <p className="my-1.5 text-ink2">整理于 <time className="font-mono-num">{planTime(note.as_of)}</time> · {note.question}</p>
    {note.facts.map((f, i) => <p className={"font-mono-num mb-1 break-words " + (f.risk ? "text-gold" : "")} key={i}>
      <time className="text-ink2">{f.day ?? "日期待核"}</time>　{f.text}
    </p>)}
    {note.omitted > 0 && <p className="text-ink2">另有 {note.omitted} 条未纳入摘录</p>}
  </details>;
}

