import { readable, type AdvisorThoughtState } from "./advisorTypes";

export function AdvisorThinkingBlock({ state, busy }: { state: AdvisorThoughtState; busy?: boolean }) {
  const { thought, toolSteps = [], sources = [], statusLabel } = state;
  if (!busy && !thought && !toolSteps.length && !sources.length) return null;
  return (
    <details className="my-2 min-w-0 rounded-lg border border-hairline bg-subtle px-2.5 text-xs leading-5 text-ink1 transition-colors duration-150 [overflow-wrap:anywhere]">
      <summary className="cursor-pointer select-none py-1.5 transition-colors hover:text-optic">
        推演与取证过程
        {busy ? (
          <span role="status" className="ml-2">
            {readable(statusLabel) || "正在核对资料…"}
          </span>
        ) : (
          !!toolSteps.length && (
            <span className="font-mono-num ml-2">
              已核验 {toolSteps.filter((t) => t.ok).length}/{toolSteps.length} 项
            </span>
          )
        )}
      </summary>
      <div className="space-y-2 border-t border-hairline py-2">
        {toolSteps.map((step, i) => (
          <p key={i} className="font-mono-num">
            {step.ok ? "已核验" : "资料不足"} · {readable(step.label)}
          </p>
        ))}
        {thought && (
          <div>
            <strong>思考摘要</strong>
            <p className="font-mono-num whitespace-pre-wrap">{readable(thought)}</p>
          </div>
        )}
        {sources.map((s, i) => (
          <div key={i} title={readable(s.snippet)}>
            <time className="font-mono-num">
              {readable(s.published_at).replace("T", " ").slice(0, 16) || "发布时间待核"}
            </time>
            <span> · {readable(s.source_label)}</span>
            <p>{readable(s.title)}</p>
          </div>
        ))}
      </div>
    </details>
  );
}
