import { Pencil, Radar } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { AnatomyActiveTrack } from "@/types/terminal";

interface Props {
  track: AnatomyActiveTrack;
  day?: string;
  onSelect: (id: string) => void;
  onEdit?: () => void;
}

function ReturnMetric({ days, change, count }: { days: number; change: number | null; count: number }) {
  const tone = !change ? "text-ink2" : change > 0 ? "text-up" : "text-down";
  const label = days === 1 ? "当日" : days + "日";
  return (
    <span className="inline-flex items-baseline gap-1 whitespace-nowrap" title={label + "涨跌幅，等权计算 " + count + " 只"}>
      {label}
      <b className={tone}>{fmtPct(change)}</b>
      {days !== 1 && <span className="text-[10px] text-ink2">{count}只</span>}
    </span>
  );
}

export function AtlasMetrics({ track, day, onSelect, onEdit }: Props) {
  const lag = track.laggard_part_lag_5d;
  const lagging = track.parts.find((part) => part.code === track.laggard_part_code);
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-hairline px-1 pb-1.5 text-[11px] text-ink2">
      <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
        <strong className="text-xs text-ink1">{track.name}</strong>
        <span className="font-mono-num text-ink2">{day || "暂无行情"} · 成分 {track.stock_count}/{track.universe_count}</span>
        {onEdit && <button type="button" className="desk-button text-optic" onClick={onEdit}>
          <Pencil size={12} />编辑图谱
        </button>}
      </div>
      <div className="font-mono-num flex flex-wrap gap-x-3 gap-y-1">
        <ReturnMetric days={1} change={track.pct_chg} count={track.stock_count} />
        <ReturnMetric days={5} change={track.cum_5d_pct} count={track.sample_5d} />
        <ReturnMetric days={20} change={track.cum_20d_pct} count={track.sample_20d} />
        {track.total_amount_yi != null && <span>成交 <b className="text-ink1">{track.total_amount_yi.toFixed(1)} 亿</b></span>}
      </div>
      {lagging && lag != null && lag > 0 && (
        <button type="button" className="inline-flex min-h-6 items-center gap-1 rounded-subtle border border-hairline bg-rail px-2 text-optic hover:bg-optic/20"
          onClick={() => onSelect(lagging.part_id)}>
          <Radar size={13} />
          {lagging.name} · 5日落后 {lag.toFixed(1)} 个百分点
        </button>
      )}
    </div>
  );
}

