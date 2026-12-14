import { pulseValue } from "@/lib/marketPulse";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { RollingDayPulse } from "@/types/terminal";

const indices = [
  ["上证指数", "shPct"],
  ["创业板指", "cyPct"],
  ["科创50", "kcPct"],
] as const;

/** Daily changes up to and including the selected trading day. */
function DailyChanges({ values }: { values: number[] }) {
  if (values.length < 2 || !values.every(Number.isFinite)) return null;
  const bound = Math.max(0.01, ...values.map(Math.abs));
  const points = values.map((v, i) => `${(i * 50) / (values.length - 1)},${10 - (v / bound) * 9}`).join(" ");
  return (
    <svg
      width="50"
      height="20"
      viewBox="0 0 50 20"
      className="hidden overflow-visible min-[1340px]:block"
      aria-hidden
    >
      <path d="M0 10H50" stroke="currentColor" opacity=".35" strokeDasharray="2 2" />
      <polyline
        points={points}
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
        strokeLinecap="round"
        fill="none"
      />
    </svg>
  );
}

export function MarketIndexStrip({ days, index }: { days: RollingDayPulse[]; index: number }) {
  const day = days[index];
  if (!day) return null;
  const history = days.slice(Math.max(0, index - 15), index + 1);
  return (
    <div className="hidden items-center gap-3 whitespace-nowrap text-xs lg:flex xl:gap-5">
      <time
        dateTime={day.iso}
        title={"指数日期 " + day.iso}
        className="font-mono-num -mr-1 text-[11px] text-ink2"
      >
        {day.iso.slice(5)}
      </time>
      {indices.map(([label, key], idx) => {
        const change = pulseValue(day, key);
        const hasHistory = history.every((d) => pulseValue(d, key) != null);
        return (
          <div
            key={key}
            title={`${day.iso} · ${label}近 ${history.length} 个交易日涨跌幅`}
            className={`${idx === 2 ? "hidden min-[1150px]:flex" : "flex"} items-center gap-2 ${(change ?? 0) > 0 ? "text-up" : (change ?? 0) < 0 ? "text-down" : "text-ink2"}`}
          >
            <span className="text-ink2">{label}</span>
            {idx === 0 && (pulseValue(day, "shClose") ?? 0) > 0 && (
              <b className="font-mono-num">{fmtPrice(day.shClose)}</b>
            )}
            <b className="font-mono-num">{change == null ? "待更新" : fmtPct(change)}</b>
            {hasHistory && <DailyChanges values={history.map((d) => d[key])} />}
          </div>
        );
      })}
      <span className="hidden text-ink2 min-[1570px]:inline">
        成交额 <b className="font-mono-num text-ink1">{day.amt}</b>
      </span>
    </div>
  );
}
