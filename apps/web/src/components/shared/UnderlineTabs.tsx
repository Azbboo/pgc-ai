"use client";

import type { ReactNode } from "react";

export type UnderlineTabTone = "optic" | "up" | "gold" | "purple";

export interface UnderlineTabItem<T extends string = string> {
  key: T;
  label: string;
  icon?: ReactNode;
  badge?: string | number | null;
  tone?: UnderlineTabTone;
  title?: string;
}

interface UnderlineTabsProps<T extends string = string> {
  items: UnderlineTabItem<T>[];
  activeKey: T;
  onChange: (key: T) => void;
  ariaLabel: string;
  size?: "sm" | "md";
  leftSlot?: ReactNode;
  rightSlot?: ReactNode;
  className?: string;
}

function activeBorderClass(tone: UnderlineTabTone = "optic"): string {
  switch (tone) {
    case "up":
      return "border-up text-up";
    case "gold":
      return "border-gold text-gold";
    case "purple":
      return "border-purpleWarn text-purpleWarn";
    case "optic":
    default:
      return "border-optic text-optic";
  }
}

/**
 * Clean flat underline tab bar replacing chunky pill/button rows across workspace pages.
 */
export function UnderlineTabs<T extends string = string>({
  items,
  activeKey,
  onChange,
  ariaLabel,
  size = "md",
  leftSlot,
  rightSlot,
  className = "",
}: UnderlineTabsProps<T>) {
  const padCls = size === "sm" ? "px-2.5 py-2 text-[11px]" : "px-3 py-2.5 text-xs";

  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-2 border-b border-hairline ${className}`}
    >
      <div className="flex min-w-0 flex-wrap items-center gap-3">
        {leftSlot}
        <div role="tablist" aria-label={ariaLabel} className="flex flex-wrap items-center gap-1">
          {items.map((item) => {
            const active = item.key === activeKey;
            return (
              <button
                key={item.key}
                type="button"
                role="tab"
                aria-selected={active}
                title={item.title}
                onClick={() => onChange(item.key)}
                className={`-mb-px inline-flex items-center gap-1.5 whitespace-nowrap border-b-2 font-medium transition-colors ${padCls} ${
                  active
                    ? `${activeBorderClass(item.tone)} font-semibold`
                    : "border-transparent text-ink2 hover:border-hairline hover:text-ink1"
                }`}
              >
                {item.icon}
                <span>{item.label}</span>
                {item.badge !== undefined && item.badge !== null && item.badge !== "" && (
                  <span
                    className={`font-mono-num rounded-full px-1.5 py-0.5 text-[9.5px] font-bold leading-none ${
                      active ? "bg-optic/15 text-current" : "bg-subtle text-ink2"
                    }`}
                  >
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      {rightSlot && <div className="flex flex-wrap items-center gap-2">{rightSlot}</div>}
    </div>
  );
}
