import { readable, type AdvisorThoughtState } from "./advisorTypes";
export function AdvisorDebateCards({ state }: { state: AdvisorThoughtState }) {
  const { deepConsult, debateViews, verdict, degraded } = state;
  const pair = (["bull", "bear"] as const).map((role) =>
    debateViews?.find((v) => v.role === role && v.source === "llm" && v.text)
  );
  const showPair = deepConsult && pair.every(Boolean);
  if (degraded || (!verdict && !showPair)) return null;
  return (
    <section className="font-mono-num my-2 space-y-2 text-xs leading-5 text-ink1 [overflow-wrap:anywhere]">
      {verdict && (
        <div className="space-y-1">
          <strong>立场判定 · {readable(verdict.stance)}</strong>
          {verdict.trigger && <p>触发价位 · {readable(verdict.trigger)}</p>}
          {verdict.invalidation_rule && <p>失效证伪 · {readable(verdict.invalidation_rule)}</p>}
          {verdict.counter && <p>反方风险 · {readable(verdict.counter)}</p>}
        </div>
      )}
      {showPair && (
        <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,12rem),1fr))] gap-2">
          {pair.map(
            (v) =>
              v && (
                <div
                  key={v.role}
                  className={
                    "min-w-0 rounded-md border-l-2 bg-subtle p-2 " +
                    (v.role === "bull" ? "border-up" : "border-down")
                  }
                >
                  <strong>{v.role === "bull" ? "多头主攻视角" : "空头风控反证"}</strong>
                  <p>{readable(v.text)}</p>
                </div>
              )
          )}
        </div>
      )}
    </section>
  );
}
