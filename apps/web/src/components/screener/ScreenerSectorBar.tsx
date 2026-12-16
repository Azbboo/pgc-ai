import { X } from "lucide-react";
import type { TimelineSectorScope } from "@/types/terminal";

export function ScreenerSectorBar({ drillSector, scope, onClear }: {
  drillSector: { name?: string; code: string };
  scope?: TimelineSectorScope | null;
  onClear: () => void;
}) {
  return (
    <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-optic/35 bg-optic/10 px-2.5 py-1 text-[11px]">
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded bg-optic px-1.5 py-0.5 text-[10px] font-bold text-[var(--control-ink)]">限定板块</span>
        <span className="font-bold text-ink1">
          {scope?.sector_name || drillSector.name || drillSector.code}
        </span>
        {scope && (
          <span className="font-mono-num tabular-nums text-[10.5px] text-ink2">
            策略命中 <b className="text-up">{scope.strategy_matched_count}</b> 只 · 已返回成分{" "}
            <b className="text-ink1">{scope.total_returned}</b> / {scope.member_count} 只
          </span>
        )}
      </div>
      <button
        type="button"
        onClick={onClear}
        className="inline-flex items-center gap-1 rounded border border-optic/40 bg-panel px-2 py-0.5 text-[10.5px] font-medium text-optic hover:bg-optic hover:text-[var(--control-ink)]"
      >
        清除板块限定
        <X className="h-3 w-3" />
      </button>
    </div>
  );
}
