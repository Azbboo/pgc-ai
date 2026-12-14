import { PgcBrandMark } from "./PgcBrandMark";
import { SkeletonBlock } from "./SkeletonLoader";

export function TerminalBootScreen({ label = "正在校准交易台" }: { label?: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex min-h-[100dvh] w-full flex-col items-center justify-center gap-3.5 bg-app px-4 text-ink1"
    >
      <div aria-hidden className="relative grid size-16 place-items-center rounded-md border border-hairline bg-panel">
        <span className="absolute -inset-x-1.5 top-1/2 h-px border-x-[10px] border-optic/50" />
        <span className="absolute -inset-y-1.5 left-1/2 w-px border-y-[10px] border-optic/50" />
        <PgcBrandMark size={38} />
      </div>
      <div aria-hidden className="h-[2px] w-[136px] overflow-hidden bg-subtle">
        <div className="pgc-boot-beam h-full w-1/3 bg-optic" />
      </div>
      <span className="font-mono-num text-[11px] text-ink2">{label}</span>
    </div>
  );
}

type Variant = "watch" | "ladder" | "split" | "ledger" | "options";

function Rows({ columns = 2, count = 14 }: { columns?: number; count?: number }) {
  return (
    <div className="min-h-0 divide-y divide-hairline overflow-hidden">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="flex h-9 items-center justify-between gap-4 px-3">
          {Array.from({ length: columns }, (_, j) => (
            <SkeletonBlock key={j} className={j === 0 ? "h-2.5 w-1/3 max-w-24" : "h-2 w-1/4 max-w-14"} />
          ))}
        </div>
      ))}
    </div>
  );
}

function ChartFrame() {
  return (
    <div className="pgc-optic-grid relative min-h-0 overflow-hidden bg-panel">
      <div className="absolute inset-x-0 top-[44%] border-t border-dashed border-line-strong" />
      <div className="absolute inset-y-0 left-[58%] border-l border-dashed border-line-strong" />
      <div className="absolute left-[58%] top-[44%] size-2 -translate-x-1/2 -translate-y-1/2 border border-optic/50 bg-panel" />
      <div className="flex gap-3 p-3">
        <SkeletonBlock className="h-3 w-20" />
        <SkeletonBlock className="h-3 w-12" />
      </div>
    </div>
  );
}

function Metrics() {
  return (
    <div className="grid grid-cols-4 divide-x divide-hairline bg-panel">
      {[0, 1, 2, 3].map((index) => (
        <div key={index} className="space-y-2 p-3">
          <SkeletonBlock className="h-2 w-2/3 max-w-16" />
          <SkeletonBlock className="h-4 w-full max-w-24" />
        </div>
      ))}
    </div>
  );
}

function LadderFrame() {
  return (
    <div className="grid h-full grid-rows-[3fr_2fr] divide-y divide-hairline">
      <div className="grid min-h-0 bg-panel md:grid-cols-[3fr_1fr]">
        <div className="grid grid-rows-5 divide-y divide-hairline">
          {["border-l-up", "border-l-up", "border-l-down", "border-l-gold", "border-l-gold"].map((tone, i) => (
            <div key={i} className={`flex items-center gap-3 border-l-2 px-3 ${tone}`}>
              <SkeletonBlock className="h-2.5 w-1/5 max-w-24" />
              {Array.from({ length: i === 2 ? 0 : i + 1 }, (_, j) => (
                <SkeletonBlock key={j} className="h-3/5 max-h-10 max-w-40 flex-1" />
              ))}
            </div>
          ))}
        </div>
        <div className="hidden overflow-hidden border-l border-hairline bg-rail/50 md:block"><Rows /></div>
      </div>
      <div className="grid grid-cols-2 divide-x divide-hairline">
        <ChartFrame />
        <ChartFrame />
      </div>
    </div>
  );
}

const columns = {
  watch: "lg:grid-cols-[240px_minmax(0,1fr)_310px]",
  options: "lg:grid-cols-[220px_minmax(0,1fr)_290px]",
  split: "lg:grid-cols-[280px_minmax(0,1fr)]",
};

function DeskFrame({ variant }: { variant: Variant }) {
  if (variant === "ladder") return <LadderFrame />;
  if (variant === "ledger") {
    return (
      <div className="divide-y divide-hairline bg-panel">
        <Metrics />
        <Rows columns={6} count={24} />
      </div>
    );
  }
  return (
    <div className={`grid h-full grid-rows-1 divide-hairline bg-panel lg:divide-x ${columns[variant]}`}>
      <div className="hidden overflow-hidden lg:block"><Rows count={24} /></div>
      <div className="grid grid-rows-[3fr_2fr] divide-y divide-hairline">
        <ChartFrame />
        {variant === "options" ? (
          <div className="grid grid-cols-[1fr_16%_1fr] divide-x divide-hairline overflow-hidden">
            <Rows columns={3} />
            <div className="overflow-hidden bg-rail"><Rows columns={1} /></div>
            <Rows columns={3} />
          </div>
        ) : (
          <div className="overflow-hidden">
            <Metrics />
            <Rows columns={4} />
          </div>
        )}
      </div>
      {variant !== "split" && (
        <div className="hidden flex-col gap-4 overflow-hidden bg-rail/50 lg:flex">
          <Metrics />
          <Rows count={4} />
          <div className="space-y-2 border-t border-hairline p-3">
            <SkeletonBlock className="h-2 w-5/6" />
            <SkeletonBlock className="h-2 w-2/3" />
            <SkeletonBlock className="h-2 w-3/4" />
          </div>
          <div className="mx-3 mb-3 mt-auto h-20 rounded-md border border-hairline bg-panel" />
        </div>
      )}
    </div>
  );
}

export function WorkspaceRouteSkeleton({ variant, label }: { variant: Variant; label: string }) {
  return (
    <div
      role="status"
      aria-busy="true"
      aria-label={label}
      data-workspace-skeleton={variant}
      className="flex h-full min-h-[360px] w-full min-w-0 flex-col overflow-hidden bg-app"
    >
      <div className="flex h-9 shrink-0 items-center justify-between gap-3 border-b border-hairline bg-panel px-2.5">
        <div aria-hidden className="flex h-full min-w-0 items-center gap-4 overflow-hidden">
          <div className="flex h-full items-center border-b-2 border-optic/50"><SkeletonBlock className="h-2 w-12" /></div>
          <SkeletonBlock className="h-2 w-14" />
          <SkeletonBlock className="h-2 w-10" />
        </div>
        <span className="flex shrink-0 items-center gap-2 text-[11px] text-ink2">
          <span className="size-1.5 rounded-full bg-optic motion-safe:animate-pulse" />
          {label}
        </span>
      </div>
      <div aria-hidden className="min-h-0 flex-1 basis-0 overflow-hidden">
        <DeskFrame variant={variant} />
      </div>
    </div>
  );
}
