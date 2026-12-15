"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";

type Props<T extends string> = {
  "aria-label": string;
  value: T;
  options: readonly (readonly [T, string])[];
  onChange: (value: T) => void;
  disabled?: boolean;
  className?: string;
};

export function PrecisionSelect<T extends string>({
  "aria-label": label, value, options, onChange, disabled, className = "",
}: Props<T>) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const [cursor, setCursor] = useState<number | null>(null);
  const selected = options.findIndex(([key]) => key === value);
  const open = cursor !== null && !disabled && !!options.length;
  const active = Math.min(cursor ?? 0, options.length - 1);

  function close() {
    setCursor(null);
    trigger.current?.focus({ preventScroll: true });
  }
  function choose(index: number) {
    close();
    if (options[index]) onChange(options[index][0]);
  }

  useLayoutEffect(() => {
    const box = list.current;
    const anchor = trigger.current;
    if (!open || !box || !anchor) return;
    function position() {
      if (!anchor || !box) return;
      const rect = anchor.getBoundingClientRect();
      const below = window.innerHeight - rect.bottom - 10;
      const above = rect.top - 10;
      const up = below < Math.min(256, box.scrollHeight) && above > below;
      box.style.minWidth = rect.width + "px";
      box.style.maxHeight = Math.max(0, Math.min(256, up ? above : below)) + "px";
      box.style.left = Math.max(6, Math.min(rect.left, window.innerWidth - box.offsetWidth - 6)) + "px";
      box.style.top = (up ? rect.top - box.offsetHeight - 4 : rect.bottom + 4) + "px";
    }
    position();
    box.focus({ preventScroll: true });
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    return () => {
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
    };
  }, [open, options.length]);

  useLayoutEffect(() => {
    if (open) list.current?.children[active]?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  useEffect(() => {
    if (!open) return;
    const outside = (event: MouseEvent) => {
      const target = event.target as Node;
      if (trigger.current?.contains(target) || list.current?.contains(target)) return;
      // Wait for native pointer focus. Leave a newly focused control alone.
      if (document.activeElement === document.body || list.current?.contains(document.activeElement)) close();
      else setCursor(null);
    };
    document.addEventListener("click", outside, true);
    return () => document.removeEventListener("click", outside, true);
  }, [open]);

  function keyDown(event: KeyboardEvent) {
    const { key } = event;
    if (key === "Tab") {
      if (open) close();
      return;
    }
    if (!["ArrowUp", "ArrowDown", "Enter", " ", "Escape", "Home", "End"].includes(key)) return;
    if (!open && key === "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    if (key === "Escape") return close();
    if (key === "Home") return setCursor(0);
    if (key === "End") return setCursor(options.length - 1);
    if (!open) return setCursor(Math.max(0, selected));
    if (key === "Enter" || key === " ") return choose(active);
    setCursor(Math.max(0, Math.min(options.length - 1, active + (key === "ArrowUp" ? -1 : 1))));
  }

  return (
    <>
      <button
        ref={trigger}
        type="button"
        aria-label={label}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        disabled={disabled || !options.length}
        className={`desk-button font-mono-num min-w-0 ${className}`}
        onClick={() => open ? close() : setCursor(Math.max(0, selected))}
        onKeyDown={keyDown}
      >
        <span className="truncate">{options[selected]?.[1] ?? (value || "待更新")}</span>
        <ChevronDown size={12} aria-hidden className={`transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && createPortal(
        <div
          ref={list}
          id={id}
          role="listbox"
          aria-label={label}
          aria-activedescendant={id + "-" + active}
          tabIndex={-1}
          onKeyDown={keyDown}
          className="glass-surface pgc-pop-in font-mono-num fixed z-[100] max-h-64 w-max max-w-[calc(100vw-12px)] overflow-y-auto overscroll-contain rounded-[var(--subtle-radius)] border border-line-strong p-1 text-xs text-ink1 shadow-xl outline-none"
        >
          {options.map(([key, title], i) => (
            <div
              key={key}
              id={id + "-" + i}
              role="option"
              aria-selected={i === selected}
              className={`flex min-h-8 cursor-pointer items-center justify-between gap-3 rounded px-2 hover:bg-subtle ${i === active ? "bg-optic/10 text-optic" : ""}`}
              onClick={() => choose(i)}
            >
              <span className="truncate">{title}</span>
              {i === selected && <Check size={14} aria-hidden />}
            </div>
          ))}
        </div>, document.body
      )}
    </>
  );
}
