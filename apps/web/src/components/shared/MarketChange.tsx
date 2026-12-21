import { fmtPct } from "@/lib/formatters";

export function MarketChange({ value, digits = 1, unit = "%" }: {
  value?: number | null;
  digits?: number;
  unit?: string;
}) {
  const n = typeof value === "number" && Number.isFinite(value) ? value : null;
  const direction = n ? (n > 0 ? "up" : "down") : null;
  const tone = direction === "up" ? "text-up" : direction ? "text-down" : "text-ink2";
  return (
    <span
      className={"whitespace-nowrap font-mono-num tabular-nums " + tone}
      style={direction ? { color: "color-mix(in srgb, var(--" + direction + ") 76%, var(--ink-1))" } : undefined}
    >
      {n == null ? "—" : unit === "%" ? fmtPct(n, digits) : (n > 0 ? "+" : "") + n.toFixed(digits) + unit}
    </span>
  );
}
