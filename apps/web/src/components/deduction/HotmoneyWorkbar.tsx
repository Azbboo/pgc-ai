"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { SlidersHorizontal, X } from "lucide-react";

export const hotmoneyViews = ["lhb", "holdings", "seats"] as const;
const labels = { lhb: "当日龙虎榜", holdings: "游资持仓榜", seats: "席位胜率榜" };

export type HotmoneyNav = {
  hotmoneySub: (typeof hotmoneyViews)[number];
  onChangeSub: (tab: HotmoneyNav["hotmoneySub"]) => void;
};

interface HotmoneyWorkbarProps extends HotmoneyNav {
  /** Compact desktop-only primary review tab switcher (e.g. 简报 | 信号) so desktop never loses 1-click return */
  primarySlot?: ReactNode;
  /** Primary inline controls shown on desktop (>= lg) */
  children?: ReactNode;
  /** Optional popover trigger & panel for secondary controls and/or mobile filters */
  popoverLabel?: string;
  popoverContent?: ReactNode;
  /** When true, show the popover trigger on desktop too (e.g. Holdings secondary settings) */
  popoverOnDesktop?: boolean;
  /** Viewport threshold below which the popover trigger is shown ("lg" | "1400" | "always") */
  popoverShowBelow?: "lg" | "1400" | "always";
  activeFilterCount?: number;
  /** Optional right-most desktop utility slot (e.g. date picker / export) */
  rightSlot?: ReactNode;
}

export function HotmoneyWorkbar({
  hotmoneySub,
  onChangeSub,
  primarySlot,
  children,
  popoverLabel = "筛选",
  popoverContent,
  popoverOnDesktop = false,
  popoverShowBelow,
  activeFilterCount = 0,
  rightSlot,
}: HotmoneyWorkbarProps) {
  const effectivePopoverMode = popoverShowBelow ?? (popoverOnDesktop ? "always" : "lg");
  const popoverVisibilityCls =
    effectivePopoverMode === "always"
      ? "ml-auto lg:ml-0"
      : effectivePopoverMode === "1400"
        ? "ml-auto lg:ml-0 min-[1400px]:hidden"
        : "ml-auto lg:hidden";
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
        aria-label="游资龙虎榜视图"
        className="flex h-9 shrink-0 items-center gap-1.5 whitespace-nowrap border-b border-hairline bg-rail px-2.5 text-[11px] text-ink2 lg:gap-2 lg:px-3"
      >
        {primarySlot && (
          <>
            <div className="hidden shrink-0 items-center gap-1 lg:flex">{primarySlot}</div>
            <span className="hidden h-4 w-px shrink-0 bg-[var(--line-strong)] lg:inline-block" />
          </>
        )}
        {hotmoneyViews.map((tab) => (
          <button
            type="button"
            key={tab}
            aria-pressed={hotmoneySub === tab}
            onClick={() => onChangeSub(tab)}
            className={`h-full shrink-0 border-b-2 px-1 text-xs font-semibold ${
              hotmoneySub === tab
                ? "border-optic text-ink1"
                : "border-transparent hover:text-ink1"
            }`}
          >
            {labels[tab]}
          </button>
        ))}

        {children && (
          <>
            <span className="hidden h-4 w-px shrink-0 bg-[var(--line-strong)] lg:inline-block" />
            <div className="hidden min-w-0 flex-1 items-center gap-1.5 overflow-x-auto [scrollbar-width:none] lg:flex">
              {children}
            </div>
          </>
        )}

        {popoverContent && (
          <button
            type="button"
            aria-expanded={open}
            aria-label={popoverLabel}
            onClick={() => setOpen((v) => !v)}
            className={`inline-flex h-7 shrink-0 items-center gap-1 rounded-subtle border px-2 text-[11px] font-semibold ${popoverVisibilityCls} ${
              open || activeFilterCount > 0
                ? "border-optic/60 bg-optic/10 text-optic"
                : "border-hairline bg-subtle text-ink1 hover:border-optic/50"
            }`}
          >
            {open ? <X className="h-3 w-3" /> : <SlidersHorizontal className="h-3 w-3" />}
            <span>{popoverLabel}</span>
            {activeFilterCount > 0 && (
              <span className="font-mono-num rounded-subtle bg-optic/20 px-1 text-[10px]">
                {activeFilterCount}
              </span>
            )}
          </button>
        )}

        {rightSlot && (
          <div className="ml-auto hidden shrink-0 items-center gap-1.5 lg:flex">
            {rightSlot}
          </div>
        )}
      </nav>

      {open && popoverContent && (
        <div
          role="dialog"
          aria-label={popoverLabel}
          className="absolute inset-x-2 top-full z-40 mt-1 space-y-2.5 rounded-card border border-line-strong bg-panel p-3 shadow-xl sm:left-auto sm:right-3 sm:w-80"
        >
          {popoverContent}
        </div>
      )}
    </div>
  );
}
