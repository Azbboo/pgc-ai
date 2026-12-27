"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { SlidersHorizontal, X } from "lucide-react";

export const kolViews = [
  ["rankings", "热议方向与个股", "热议榜"],
  ["recent", "最新实盘点评", "实盘点评"],
  ["leaderboard", "实盘博主胜率榜", "胜率榜"],
] as const;

export type KolSubMode = (typeof kolViews)[number][0];

export type KolNav = {
  subMode: KolSubMode;
  onChangeSub: (tab: KolSubMode) => void;
};

interface KolWorkbarProps extends KolNav {
  /** Compact controls shown inline on desktop (>= lg) */
  desktopControls?: ReactNode;
  /** Filter drawer content opened via compact button on mobile (< lg) */
  mobileFilterPanel?: ReactNode;
  /** Number of active non-default filters for mobile badge */
  activeFilterCount?: number;
  filterButtonLabel?: string;
}

export function KolWorkbar({
  subMode,
  onChangeSub,
  desktopControls,
  mobileFilterPanel,
  activeFilterCount = 0,
  filterButtonLabel = "筛选",
}: KolWorkbarProps) {
  const [open, setOpen] = useState(false);
  const hostRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (hostRef.current && !hostRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div ref={hostRef} className="relative shrink-0">
      <nav
        aria-label="选手热议子视图"
        className="flex h-9 shrink-0 items-center gap-1.5 border-b border-hairline bg-rail px-2.5 text-[11px] text-ink2 lg:gap-2 lg:px-3"
      >
        <div className="flex h-full min-w-0 items-center gap-2 lg:gap-3">
          {kolViews.map(([key, label, shortLabel]) => {
            const active = subMode === key;
            return (
              <button
                key={key}
                type="button"
                aria-pressed={active}
                onClick={() => onChangeSub(key)}
                className={`h-full shrink-0 border-b-2 px-1 text-xs font-semibold transition-colors ${
                  active
                    ? "border-optic text-ink1"
                    : "border-transparent text-ink2 hover:text-ink1"
                }`}
              >
                <span className="hidden sm:inline">{label}</span>
                <span className="sm:hidden">{shortLabel}</span>
              </button>
            );
          })}
        </div>

        {desktopControls && (
          <>
            <span className="hidden h-4 w-px shrink-0 bg-[var(--line-strong)] lg:inline-block" />
            <div className="hidden min-w-0 flex-1 items-center justify-between gap-2 lg:flex">
              {desktopControls}
            </div>
          </>
        )}

        {mobileFilterPanel && (
          <button
            type="button"
            aria-expanded={open}
            aria-label={filterButtonLabel}
            onClick={() => setOpen((v) => !v)}
            className={`ml-auto inline-flex h-7 shrink-0 items-center gap-1 rounded-subtle border px-2 text-[11px] font-semibold lg:hidden ${
              open || activeFilterCount > 0
                ? "border-optic/60 bg-optic/10 text-optic"
                : "border-hairline bg-subtle text-ink1"
            }`}
          >
            {open ? <X className="h-3 w-3" /> : <SlidersHorizontal className="h-3 w-3" />}
            <span>{filterButtonLabel}</span>
            {activeFilterCount > 0 && (
              <span className="font-mono-num rounded-subtle bg-optic/20 px-1 text-[10px]">
                {activeFilterCount}
              </span>
            )}
          </button>
        )}
      </nav>

      {open && mobileFilterPanel && (
        <div
          role="dialog"
          aria-label="选手热议筛选"
          className="absolute inset-x-2 top-full z-40 mt-1 space-y-2.5 rounded-card border border-line-strong bg-panel p-3 shadow-xl lg:hidden"
        >
          {mobileFilterPanel}
        </div>
      )}
    </div>
  );
}
