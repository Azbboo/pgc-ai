"use client";

import { Check } from "lucide-react";
import { OPTIC_THEMES, THEME_META, type ThemePreview } from "@/lib/themeRegistry";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { OpticTheme } from "@/types/core";

function SkinSample({ id }: { id: OpticTheme }) {
  const { swatch, tone } = THEME_META[id];
  const preview: ThemePreview = THEME_META[id].preview;
  const ink = id === "amber" ? "#f6f1e6" : tone === "dark" ? "#f2f4f8" : "#0f172a";
  const face = preview.hasSerif ? "var(--font-serif-display)" : preview.hasMonoTitle ? "var(--font-mono)" : "var(--font-sans)";
  return (
    <span
      aria-hidden="true"
      className="flex h-[24px] w-[32px] shrink-0 gap-[2px] border p-[2px]"
      style={{ backgroundColor: swatch.app, borderColor: ink + "33", borderRadius: preview.radius }}
    >
      <span className="w-[3px]" style={{ backgroundColor: swatch.control, borderRadius: preview.radius }} />
      <span
        className="grid flex-1 place-items-center border text-[10px] font-bold leading-none"
        style={{
          backgroundColor: swatch.panel, color: ink, fontFamily: face,
          borderColor: ink + "33", borderRadius: preview.radius,
          borderTopColor: preview.topRule ? (id === "amber" ? swatch.gold : ink) : undefined,
          borderTopWidth: id === "paper" ? 2 : 1,
          boxShadow: preview.elevated ? "0 1px 3px #0003" : undefined,
        }}
      >
        Aa
      </span>
    </span>
  );
}

export function ThemeCards({ variant }: { variant: "popover" | "settings" | "onboarding" }) {
  const active = useTerminalStore((s) => s.opticTheme);
  const setTheme = useTerminalStore((s) => s.setOpticTheme);
  const onboarding = variant === "onboarding";

  return (
    <fieldset className={onboarding ? "mt-4 min-w-0" : "min-w-0"}>
      <legend className={onboarding ? "mb-2 text-xs font-semibold text-ink2" : "sr-only"}>看盘主题</legend>
      <div className={`grid grid-cols-2 gap-1.5 ${variant === "popover" ? "" : "sm:grid-cols-3"}`}>
        {OPTIC_THEMES.map((id) => {
          const { name, craftTag, shortDesc } = THEME_META[id];
          const selected = active === id;
          return (
            <button
              key={id}
              type="button"
              aria-label={name}
              aria-pressed={selected}
              title={craftTag}
              onClick={() => setTheme(id)}
              className={`pgc-theme-card flex h-[44px] min-w-0 items-center gap-[5px] border px-[6px] text-left transition-colors
                hover:border-line-strong aria-pressed:border-optic/60 aria-pressed:bg-[var(--control-selected)]
                ${selected ? "text-ink1" : "border-hairline bg-subtle/40 text-ink2 hover:text-ink1"}`}
            >
              <SkinSample id={id} />
              <span className="flex-1 whitespace-nowrap">
                <span className="flex items-center justify-between text-xs font-semibold leading-4 text-ink1">
                  {name}
                  {selected && <Check aria-hidden size={13} strokeWidth={2.25} className="shrink-0 text-optic" />}
                </span>
                <span className="block text-[10px] leading-[14px]">{shortDesc}</span>
              </span>
            </button>
          );
        })}
      </div>
    </fieldset>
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
