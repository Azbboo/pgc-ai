import type { KolStanceCounts } from "@/types/terminal";

export function MiniStanceBar({ counts }: { counts: KolStanceCounts }) {
  const total = Math.max(1, counts.BULL + counts.PULLBACK + counts.DIVERGE + counts.BEAR);
  const pct = (v: number) => `${Math.round((v / total) * 100)}%`;
  return (
    <div className="space-y-1">
      <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-subtle">
        {counts.BULL > 0 && <div className="bg-up" style={{ width: pct(counts.BULL) }} />}
        {counts.PULLBACK > 0 && <div className="bg-gold" style={{ width: pct(counts.PULLBACK) }} />}
        {counts.DIVERGE > 0 && (
          <div className="bg-ink2/50" style={{ width: pct(counts.DIVERGE) }} />
        )}
        {counts.BEAR > 0 && <div className="bg-down" style={{ width: pct(counts.BEAR) }} />}
      </div>
      <div className="font-mono-num flex flex-wrap gap-2 text-[10px] text-ink2">
        {counts.BULL > 0 && <span className="text-up">看多 {counts.BULL}</span>}
        {counts.PULLBACK > 0 && <span className="text-gold">低吸 {counts.PULLBACK}</span>}
        {counts.DIVERGE > 0 && <span>分歧 {counts.DIVERGE}</span>}
        {counts.BEAR > 0 && <span className="text-down">避险 {counts.BEAR}</span>}
      </div>
    </div>
  );
}
