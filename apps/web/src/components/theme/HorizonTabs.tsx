export type ThemeHorizonKey = "intraday" | "5" | "10" | "20" | "60";
const periods: ThemeHorizonKey[] = ["intraday", "5", "10", "20", "60"];

export function HorizonTabs({
  value,
  onChange,
  label,
}: {
  value: ThemeHorizonKey;
  onChange: (horizon: ThemeHorizonKey) => void;
  label: string;
}) {
  return (
    <div className="flex max-w-full items-center rounded-subtle border border-hairline bg-rail p-0.5" role="group" aria-label={label}>
      {periods.map((t) => (
        <button
          type="button"
          key={t}
          aria-label={t === "intraday" ? "当日分时" : "近" + t + "日"}
          aria-pressed={value === t}
          onClick={() => onChange(t)}
          className="min-h-8 min-w-0 whitespace-nowrap rounded-subtle px-1.5 text-xs font-medium text-ink2 transition-colors hover:text-ink1 aria-pressed:bg-panel aria-pressed:font-semibold aria-pressed:text-optic sm:px-2.5"
        >
          {t === "intraday" ? (
            <>
              <span className="max-[389px]:hidden">当日</span>分时
            </>
          ) : (
            <>
              <span className="max-[389px]:hidden">近</span>
              {t}日
            </>
          )}
        </button>
      ))}
    </div>
  );
}
