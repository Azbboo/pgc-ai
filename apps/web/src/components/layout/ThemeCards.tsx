"use client";

import { Check } from "lucide-react";
import { DARK_THEMES, LIGHT_THEMES, THEME_META, type ThemePreview } from "@/lib/themeRegistry";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { OpticTheme } from "@/types/core";

function SkinSample({ id }: { id: OpticTheme }) {
  const { swatch, tone } = THEME_META[id];
  const preview: ThemePreview = THEME_META[id].preview;
  const ink = id === "amber" ? "#f6f1e6" : id === "console" ? "#f3f5f8" : tone === "dark" ? "#f2f4f8" : "#0f172a";
  const rule = id === "console" ? "#cbd5e1" : id === "amber" ? swatch.gold : ink;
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
          borderTopColor: preview.topRule ? rule : undefined,
          borderTopWidth: id === "paper" ? 2 : 1,
          boxShadow: preview.elevated ? "0 1px 3px #0003" : undefined,
        }}
      >
        Aa
      </span>
    </span>
  );
}

function ThemeGroup({ tone, compact }: { tone: "dark" | "light"; compact: boolean }) {
  const active = useTerminalStore((s) => s.opticTheme);
  const setTheme = useTerminalStore((s) => s.setOpticTheme);
  const dark = tone === "dark";
  const themes = dark ? DARK_THEMES : LIGHT_THEMES;
  const columns = compact ? "" : dark ? "sm:grid-cols-4" : "sm:grid-cols-3";
  const cardLayout = dark
    ? (compact ? "" : "sm:gap-1 sm:px-1")
    : (compact ? "last:col-span-2" : "last:col-span-2 sm:last:col-span-1");

  return (
    <fieldset className="min-w-0">
      <legend className="mb-1 text-[10px] font-medium text-ink2">{dark ? "深色材质" : "浅色材质"}</legend>
      <div className={`grid grid-cols-2 gap-1.5 ${columns}`}>
        {themes.map((id) => {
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
                ${cardLayout}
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

export function ThemeCards({ variant }: { variant: "popover" | "settings" | "onboarding" }) {
  const onboarding = variant === "onboarding";
  const compact = variant === "popover";
  return (
    <fieldset className={onboarding ? "mt-4 min-w-0" : "min-w-0"}>
      <legend className={onboarding ? "mb-2 text-xs font-semibold text-ink2" : "sr-only"}>看盘主题</legend>
      <div className="grid gap-2">
        <ThemeGroup tone="dark" compact={compact} />
        <ThemeGroup tone="light" compact={compact} />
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
