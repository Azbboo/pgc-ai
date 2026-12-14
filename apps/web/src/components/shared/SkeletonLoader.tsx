interface SkeletonBlockProps {
  className?: string;
}

export function SkeletonBlock({ className = "h-4 w-full" }: SkeletonBlockProps) {
  return <div className={`pgc-skeleton ${className}`} aria-hidden="true" />;
}

/** Optical darkroom chart skeleton with subtle gridlines and shimmering bars. */
export function ChartSkeleton({
  heightClass = "h-[280px]",
  label = "正在加载图表数据",
}: {
  heightClass?: string;
  label?: string;
}) {
  const heights = [38, 62, 48, 76, 54, 84, 66, 44, 72, 58, 82, 46];
  return (
    <div
      className={`relative flex ${heightClass} w-full flex-col justify-between overflow-hidden rounded-md border border-hairline bg-app/60 p-3`}
      aria-busy="true"
      aria-label={label}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <SkeletonBlock className="h-3.5 w-28" />
          <SkeletonBlock className="h-3 w-16 opacity-70" />
        </div>
        <div className="flex items-center gap-1.5">
          <SkeletonBlock className="h-4 w-12" />
          <SkeletonBlock className="h-4 w-12" />
        </div>
      </div>

      <div className="relative my-3 flex flex-1 items-end gap-2 px-1">
        <div className="pointer-events-none absolute inset-0 flex flex-col justify-between opacity-35">
          <div className="border-t border-dashed border-hairline" />
          <div className="border-t border-dashed border-hairline" />
          <div className="border-t border-dashed border-hairline" />
        </div>
        {heights.map((h, i) => (
          <div
            key={i}
            className="pgc-skeleton flex-1"
            style={{ height: `${h}%`, animationDelay: `${i * 75}ms` }}
          />
        ))}
      </div>

      <div className="flex items-center justify-between text-[10px] text-ink2">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-1.5 w-1.5 motion-safe:animate-pulse rounded-[3px] bg-optic/80" />
          {label.replace(/[.…]+$/, "")}…
        </span>
        <div className="flex gap-3">
          <SkeletonBlock className="h-2.5 w-10" />
          <SkeletonBlock className="h-2.5 w-10" />
          <SkeletonBlock className="h-2.5 w-10" />
        </div>
      </div>
    </div>
  );
}

/** Shimmering rows skeleton for screener / theme / lhb tables and watchlists. */
export function TableRowsSkeleton({
  rows = 6,
  cols = 5,
  compact = false,
}: {
  rows?: number;
  cols?: number;
  compact?: boolean;
}) {
  return (
    <div className="divide-y divide-hairline overflow-hidden rounded-md border border-hairline bg-panel" aria-busy="true">
      {Array.from({ length: rows }).map((_, rIdx) => (
        <div
          key={rIdx}
          className={`flex items-center gap-2.5 px-2.5 ${
            compact ? "py-1.5" : "py-2.5"
          }`}
        >
          <SkeletonBlock className="h-3.5 w-16 shrink-0" />
          {Array.from({ length: Math.max(1, cols - 1) }).map((__, cIdx) => (
            <SkeletonBlock
              key={cIdx}
              className={`h-3 flex-1 ${cIdx === cols - 2 ? "max-w-[72px]" : ""}`}
            />
          ))}
        </div>
      ))}
    </div>
  );
}

/** Multi-card shimmer skeleton for review workspaces, dossiers, and drill rooms. */
export function PanelCardSkeleton({
  cards = 3,
  label = "正在同步盘面数据",
}: {
  cards?: number;
  label?: string;
}) {
  return (
    <div className="space-y-2.5 p-1" aria-busy="true" aria-label={label}>
      <div className="flex items-center gap-2 px-1 text-[11px] text-ink2">
        <span className="h-1.5 w-1.5 motion-safe:animate-pulse rounded-[3px] bg-optic" />
        <span>{label.replace(/[.…]+$/, "")}…</span>
      </div>
      <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
        {Array.from({ length: cards }).map((_, i) => (
          <div key={i} className="space-y-2.5 rounded-md border border-hairline bg-panel p-3">
            <div className="flex items-center justify-between">
              <SkeletonBlock className="h-3.5 w-24" />
              <SkeletonBlock className="h-4 w-12" />
            </div>
            <SkeletonBlock className="h-6 w-28" />
            <div className="space-y-1.5 pt-1">
              <SkeletonBlock className="h-2.5 w-full" />
              <SkeletonBlock className="h-2.5 w-4/5" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
