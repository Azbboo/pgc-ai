import { History } from "lucide-react";
import { fmtPct, safeDiv } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type { HotmoneyReviewPayload } from "@/types/terminal";

export function IndustrySample({
  rows,
  day,
  onSelect,
}: {
  rows: NonNullable<HotmoneyReviewPayload["industry_sample"]>;
  day: string;
  onSelect: (symbol: string, queue: QuickViewQueueContext) => void;
}) {
  return (
    <div className="divide-y divide-hairline">
      {rows.map((row) => {
        const queue = {
          title: row.name + " · " + day,
          items: row.leaders.map((s) => ({
            name: s.name,
            symbol: s.symbol,
            tag: fmtPct(s.pct_chg),
          })),
        };
        return (
          <div
            key={row.name}
            className="grid items-center gap-x-5 gap-y-2 py-3 sm:grid-cols-[minmax(130px,1fr)_2fr_auto]"
          >
            <div className="flex items-center justify-between gap-2 text-xs">
              <strong>{row.name}</strong>
              <span
                className={
                  "font-mono-num " + (row.change > 0 ? "text-up" : row.change < 0 ? "text-down" : "text-ink2")
                }
              >
                {fmtPct(row.change)}
              </span>
            </div>
            <div className="flex items-center gap-3 text-[11px]">
              <div className="flex h-1.5 flex-1 overflow-hidden rounded-full bg-ink2/15" aria-hidden>
                <span
                  className="rounded-full bg-up/70"
                  style={{ width: safeDiv(100 * row.rise, row.total) + "%" }}
                />
              </div>
              <span className="font-mono-num text-ink2">
                {row.rise} / {row.total} 家上涨
              </span>
            </div>
            {row.leaders[0] && (
              <button
                type="button"
                className="inline-flex items-center gap-1 py-1 text-[11px] text-optic hover:underline"
                onClick={() => useTerminalStore.getState().openDrillModal({ symbol: row.leaders[0].symbol, mode: "target" })}
              >
                <History size={13} />
                K 线练盘
              </button>
            )}
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs sm:col-span-3">
              {row.leaders.slice(0, 3).map((s) => (
                <button
                  key={s.symbol}
                  type="button"
                  data-preview-symbol={s.symbol} data-stock-name={s.name}
                  onClick={() => onSelect(s.symbol, queue)}
                  className="flex items-center gap-1 py-1 hover:text-optic"
                >
                  {s.name}{" "}
                  <span
                    className={
                      "font-mono-num " +
                      (s.pct_chg > 0 ? "text-up" : s.pct_chg < 0 ? "text-down" : "text-ink2")
                    }
                  >
                    {fmtPct(s.pct_chg)}
                  </span>
                </button>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}
