"use client";

import { Check } from "lucide-react";
import { DARK_THEMES, LIGHT_THEMES, OPTIC_THEMES, THEME_META } from "@/lib/themeRegistry";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { OpticTheme } from "@/types/core";

const groups = [
  { title: "深色夜盘", themes: DARK_THEMES },
  { title: "浅色日间", themes: LIGHT_THEMES },
];

export function ThemeCards({ variant }: { variant: "popover" | "settings" | "onboarding" }) {
  const active = useTerminalStore((s) => s.opticTheme);
  const setTheme = useTerminalStore((s) => s.setOpticTheme);

  function card(id: OpticTheme) {
    const { name, shortDesc, swatch } = THEME_META[id];
    const accent = swatch.gold !== swatch.control ? swatch.gold : "#f5f1e8";
    const selected = active === id;
    return (
      <button
        key={id}
        type="button"
        aria-pressed={selected}
        title={shortDesc}
        onClick={() => setTheme(id)}
        className={`flex min-w-0 items-center gap-1.5 rounded-md border px-1.5 text-xs font-medium transition-colors
          hover:border-line-strong aria-pressed:border-optic/60 aria-pressed:bg-[var(--control-selected)]
          ${selected ? "text-ink1" : "border-hairline bg-subtle/40 text-ink2 hover:text-ink1"}
          ${variant === "settings" ? "h-10 sm:px-2.5" : "h-8"}`}
      >
        <span
          aria-hidden="true"
          className="flex shrink-0 -space-x-0.5 rounded-full border border-hairline p-0.5"
          style={{ backgroundColor: swatch.panel }}
        >
          {[swatch.app, swatch.control, accent].map((color, index) => (
            <span
              key={index}
              className="h-2 w-2 rounded-full border border-white/20"
              style={{ backgroundColor: color, boxShadow: `0 0 0 1px ${swatch.panel}` }}
            />
          ))}
        </span>
        <span className="whitespace-nowrap">{name}</span>
        {selected && <Check aria-hidden size={13} strokeWidth={2.25} className="ml-auto shrink-0 text-optic" />}
      </button>
    );
  }

  if (variant === "onboarding") {
    return (
      <fieldset className="mt-4 min-w-0">
        <legend className="mb-2 text-xs font-semibold text-ink2">光学主题</legend>
        <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4">{OPTIC_THEMES.map(card)}</div>
      </fieldset>
    );
  }
  return (
    <div className="space-y-3">
      {groups.map(({ title, themes }) => (
        <fieldset key={title} className="min-w-0">
          <legend className="mb-1.5 text-[11px] font-medium text-ink2">{title}</legend>
          <div className={`grid grid-cols-2 gap-1.5 ${variant === "settings" ? "sm:grid-cols-3" : ""}`}>
            {themes.map(card)}
          </div>
        </fieldset>
      ))}
    </div>
  );
}

export function FollowSystemToggle() {
  const followSystem = useTerminalStore((s) => s.followSystem);
  return (
    <label className="flex cursor-pointer items-center justify-between gap-2">
      跟随系统明暗
      <input
        type="checkbox"
        checked={followSystem}
        className="h-4 w-4 accent-optic"
        onChange={(event) => useTerminalStore.setState({ followSystem: event.target.checked })}
      />
    </label>
  );
}
