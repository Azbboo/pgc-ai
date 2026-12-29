"use client";

import { Moon, Sun } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { CSS_DURATION_MS } from "@/lib/motionPresets";
import { useExitPresence, useMotionGuard } from "@/lib/useMotionGuard";
import { isLightTheme, THEME_META } from "@/lib/themeRegistry";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { FollowSystemToggle, ThemeCards } from "./ThemeCards";

export function ThemeSwitcherPopover() {
  const theme = useTerminalStore((s) => s.opticTheme);
  const toggle = useTerminalStore((s) => s.toggleOpticTheme);
  const { name, swatch } = THEME_META[theme];
  const accent = swatch.gold !== swatch.control ? swatch.gold : "#f6f1e6";
  const light = isLightTheme(theme);
  const [open, setOpen] = useState(false);
  const { motionPaused } = useMotionGuard();
  const present = useExitPresence(open, CSS_DURATION_MS.popoverOut, motionPaused);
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
            className="absolute bottom-0 right-0 h-2 w-2 rounded-full outline outline-2 outline-rail"
            style={{ background: accent }}
          />
        </span>
      </button>
      {present && (
        <section
          id={id}
          aria-label="看盘主题"
          aria-hidden={!open || undefined}
          data-state={open ? "open" : "closed"}
          inert={!open ? true : undefined}
          onClickCapture={(event) => {
            if (!open) {
              event.preventDefault();
              event.stopPropagation();
              return;
            }
            if (!group.current?.contains(document.activeElement)) {
              const target = (event.target as Element).closest<HTMLElement>("button, input");
              (target ?? trigger.current)?.focus({ preventScroll: true });
            }
          }}
          onMouseDown={(event) => {
            // A click on the checkbox label must reach its input before blur can dismiss the panel.
            if (!(event.target as Element).closest("button, input")) event.preventDefault();
          }}
          className="glass-surface pgc-overlay-popover absolute right-0 top-10 z-50 max-h-[calc(100dvh-56px)] w-[300px] max-w-[calc(100vw-16px)] space-y-3 overflow-y-auto rounded-xl p-3 text-xs text-ink1 max-[359px]:-right-[32px]"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-[13px] font-semibold">看盘主题</h2>
            <button
              type="button"
              disabled={!open}
              onClick={toggle}
              className="flex items-center gap-1 rounded-full border border-hairline bg-subtle/70 px-2.5 py-1 text-ink1 hover:border-optic/50"
            >
              {light ? <Moon size={13} strokeWidth={1.75} /> : <Sun size={13} strokeWidth={1.75} />}
              {light ? "切至深色" : "切至浅色"}
            </button>
          </div>
          <ThemeCards variant="popover" />
          <div className="border-t border-hairline pt-3">
            <FollowSystemToggle />
          </div>
        </section>
      )}
    </div>
  );
}
