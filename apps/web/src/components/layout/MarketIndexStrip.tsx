import { pulseValue } from "@/lib/marketPulse";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { deriveMoodFromDay } from "@/stores/slices/helpers";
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
      width="40"
      height="20"
      viewBox="0 0 50 20"
      className="hidden min-w-0 max-w-full overflow-visible min-[1340px]:block min-[1570px]:w-[50px]"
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

const moodLabels = {
  climax: "高潮", ferment: "发酵", start: "启动", diverge: "分歧", ebb: "退潮", ice: "冰点", unknown: "待确认",
};

function shortRegime(regime: string, day: RollingDayPulse) {
  if (regime.length <= 4) return regime;
  // A published stage takes precedence over a temperature-based estimate.
  const headline = regime.split("·", 1)[0].trim();
  const stage = Object.values(moodLabels).find((label) => headline.includes(label));
  if (stage) return stage;
  return pulseValue(day, "temp") == null ? headline.slice(0, 4) : moodLabels[deriveMoodFromDay(day)];
}

function MoodReading({ day }: { day: RollingDayPulse }) {
  const regime = day.regime?.trim() ?? "";
  const temp = pulseValue(day, "temp");
  if (!regime && temp == null) return null;
  const temperature = temp == null ? null : `${Math.round(temp)}°`;
  const limitCount = (field: "zt" | "dt") => {
    const count = pulseValue(day, field);
    return count == null ? "待更新" : `${count} 家`;
  };
  return (
    <span
      className="hidden items-center gap-1.5 rounded-full border border-[rgb(var(--mood-rgb)/0.28)] bg-[rgb(var(--mood-rgb)/0.08)] px-2 py-1 text-[11px] leading-none text-ink1 xl:inline-flex"
      title={`${day.iso} · 情绪阶段 ${regime || "待更新"} · 温度 ${temperature ?? "待更新"} · 涨停 ${limitCount("zt")} · 跌停 ${limitCount("dt")}`}
    >
      <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-[rgb(var(--mood-rgb))]" />
      {shortRegime(regime, day)}
      {temperature && <b className="font-mono-num">{temperature}</b>}
    </span>
  );
}

export function MarketIndexStrip({ days, index }: { days: RollingDayPulse[]; index: number }) {
  const day = days[index];
  if (!day) return null;
  const history = days.slice(Math.max(0, index - 15), index + 1);
  return (
    <div className="hidden min-w-0 items-center gap-3 overflow-x-auto whitespace-nowrap text-xs [scrollbar-width:none] lg:flex">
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
            className={`${idx === 2 ? "hidden min-[1150px]:flex" : "flex"} items-center gap-1.5 ${(change ?? 0) > 0 ? "text-up" : (change ?? 0) < 0 ? "text-down" : "text-ink2"}`}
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
      <MoodReading day={day} />
    </div>
  );
}
