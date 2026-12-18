"use client";

import { Moon, Sun } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { isLightTheme, THEME_META } from "@/lib/themeRegistry";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { FollowSystemToggle, ThemeCards } from "./ThemeCards";

export function ThemeSwitcherPopover() {
  const theme = useTerminalStore((s) => s.opticTheme);
  const toggle = useTerminalStore((s) => s.toggleOpticTheme);
  const skin = useTerminalStore((s) => s.visualStyle);
  const setSkin = useTerminalStore((s) => s.setVisualStyle);
  const { name, swatch } = THEME_META[theme];
  const accent = swatch.gold !== swatch.control ? swatch.gold : "#f5f1e8";
  const light = isLightTheme(theme);
  const [open, setOpen] = useState(false);
  const group = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const pointerInsideRef = useRef(false);
  const beginInteraction = () => { pointerInsideRef.current = open; };
  const id = useId();
  const dismiss = useCallback(() => setOpen(false), []);
  const close = useCallback(() => {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    if (!open) return;
    if (!group.current?.contains(document.activeElement)) {
      trigger.current?.focus({ preventScroll: true });
    }
    const outside = (event: PointerEvent) => {
      if (!group.current?.contains(event.target as Node)) dismiss();
    };
    const reset = () => { pointerInsideRef.current = false; };
    const endings = ["pointerup", "pointercancel", "mouseup", "click"];
    endings.forEach((type) => document.addEventListener(type, reset, true));
    document.addEventListener("pointerdown", outside, true);
    window.addEventListener("blur", dismiss);
    return () => {
      reset();
      endings.forEach((type) => document.removeEventListener(type, reset, true));
      document.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("blur", dismiss);
    };
  }, [open, dismiss]);

  return (
    <div
      className="relative shrink-0"
      ref={group}
      onPointerDownCapture={beginInteraction}
      onMouseDownCapture={beginInteraction}
      onBlur={(event) => {
        // WebKit blurs the trigger with no relatedTarget before a button receives its click.
        if (open && !pointerInsideRef.current && !event.currentTarget.contains(event.relatedTarget)) dismiss();
      }}
      onKeyDown={(event) => {
        if (open && event.key === "Escape") {
          event.stopPropagation();
          event.preventDefault();
          close();
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        className="desk-button"
        title={`切换看盘主题 · ${name}`}
        aria-label="切换看盘主题"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((visible) => !visible)}
      >
        <span className="relative h-[17px] w-[17px]" aria-hidden="true">
          <span className="absolute left-0 top-px h-[13px] w-[13px] rounded-full" style={{ background: swatch.control }} />
          <span
            className="absolute bottom-0 right-0 h-2 w-2 rounded-full ring-2 ring-rail"
            style={{ background: accent }}
          />
        </span>
      </button>
      {open && (
        <section
          id={id}
          aria-label="看盘主题"
          onClickCapture={(event) => {
            if (!group.current?.contains(document.activeElement)) {
              const target = (event.target as Element).closest<HTMLElement>("button, input");
              (target ?? trigger.current)?.focus({ preventScroll: true });
            }
          }}
          onMouseDown={(event) => {
            // A click on the checkbox label must reach its input before blur can dismiss the panel.
            if (!(event.target as Element).closest("button, input")) event.preventDefault();
          }}
          className="glass-surface pgc-pop-in absolute right-0 top-10 z-50 max-h-[calc(100dvh-56px)] w-[280px] max-w-[calc(100vw-16px)] space-y-3 overflow-y-auto rounded-xl p-3 text-xs text-ink1 max-[389px]:-right-9"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-[13px] font-semibold">看盘主题</h2>
            <button
              type="button"
              onClick={toggle}
              className="flex items-center gap-1 rounded-full border border-hairline bg-subtle/70 px-2.5 py-1 text-ink1 hover:border-optic/50"
            >
              {light ? <Moon size={13} strokeWidth={1.75} /> : <Sun size={13} strokeWidth={1.75} />}
              {light ? "切至深色" : "切至浅色"}
            </button>
          </div>
          <ThemeCards variant="popover" />
          <div className="space-y-3 border-t border-hairline pt-3">
            <div role="group" aria-label="界面风格" className="grid grid-cols-2 rounded-lg bg-[var(--control-track)] p-0.5">
              {(["precision", "frosted"] as const).map((value) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={skin === value}
                  onClick={() => setSkin(value)}
                  className="rounded-md py-1.5 text-ink2 hover:text-ink1 aria-pressed:bg-panel aria-pressed:font-semibold aria-pressed:text-ink1 aria-pressed:shadow-sm"
                >
                  {value === "precision" ? "光学暗房" : "极简磨砂"}
                </button>
              ))}
            </div>
            <FollowSystemToggle />
          </div>
        </section>
      )}
    </div>
  );
}
