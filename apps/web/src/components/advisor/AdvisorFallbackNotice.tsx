import { sanitizeModelNotice, type AdvisorThoughtState } from "./advisorTypes";

export function AdvisorFallbackNotice({ state }: { state: AdvisorThoughtState }) {
  if (state.degraded || !state.fallbackUsed || !state.fallbackNotice) return null;
  return (
    <p role="status" className="my-1.5 rounded-md border-l-2 border-gold border border-gold/30 bg-gold/10 px-2 py-1.5 text-xs leading-5 text-ink1 [overflow-wrap:anywhere]">
      {sanitizeModelNotice(state.fallbackNotice)}
    </p>
  );
}
