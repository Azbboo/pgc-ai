import { ChevronLeft } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { SectorResonanceItem } from "@/lib/sectorResonanceApi";
import { tone } from "./themeDiscovery";

interface Props {
  scope?: string;
  mobileDetail: boolean;
  missing?: string;
  selected: string;
  sectors: SectorResonanceItem[];
  onBack: () => void;
  onReset: () => void;
  onSelect: (code: string) => void;
}

export function ThemeMainlineBar({ scope, mobileDetail, missing, selected, sectors, onBack, onReset, onSelect }: Props) {
  return (
    <div className="flex h-8 min-w-0 shrink-0 items-center gap-1 border-b border-hairline bg-rail/60 px-2">
      {mobileDetail && (
        <button type="button" onClick={onBack} className="inline-flex h-8 shrink-0 items-center text-xs font-semibold text-optic lg:hidden">
          <ChevronLeft size={15} />返回榜单
        </button>
      )}
      <span className="font-mono-num shrink-0 px-1 text-[11px] text-ink2 sm:hidden">{scope}</span>
      {missing && (
        <button type="button" title={missing} className="desk-button shrink-0 text-gold" onClick={onReset}>
          重新选板块
        </button>
      )}
      <span className="hidden shrink-0 px-1 text-[11px] text-ink2 sm:inline">重点观察</span>
      <div className="flex h-full min-w-0 flex-1 items-center overflow-x-auto [scrollbar-width:none]">
        {sectors.slice(0, 6).map((s) => (
          <button
            key={s.sector_code}
            type="button"
            onClick={() => onSelect(s.sector_code)}
            aria-pressed={s.sector_code === selected}
            className="flex h-full shrink-0 items-center gap-2 border-b-2 border-transparent px-2 text-xs text-ink2 hover:text-ink1 aria-pressed:border-optic aria-pressed:text-ink1"
          >
            <span>{s.sector_name}</span>
            <span className={`font-mono-num font-semibold ${tone(s.avg_pct)}`}>{fmtPct(s.avg_pct)}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
