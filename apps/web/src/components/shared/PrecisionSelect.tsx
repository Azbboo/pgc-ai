"use client";

import { Fragment, useCallback, useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, Search } from "lucide-react";
import { composing } from "@/lib/composition";
import styles from "./PrecisionSelect.module.css";

type Key = string | number;
type Option<T extends Key> = { value: T; label: string; group?: string; hint?: string; disabled?: boolean };
export type PrecisionSelectOption<T extends Key> = readonly [T, string] | Option<T>;

type Props<T extends Key> = {
  "aria-label"?: string;
  id?: string;
  name?: string;
  required?: boolean;
  options: readonly PrecisionSelectOption<T>[];
  placeholder?: string;
  variant?: "compact" | "field";
  size?: "xs" | "sm" | "md";
  searchable?: boolean;
  searchPlaceholder?: string;
  disabled?: boolean;
  className?: string;
  menuClassName?: string;
} & (
  | { value: T; defaultValue?: never; onChange: (value: T) => void }
  | { value?: never; defaultValue: T; onChange?: (value: T) => void }
);

function normalize<T extends Key>(option: PrecisionSelectOption<T>): Option<T> {
  return "value" in option ? option : { value: option[0], label: option[1] };
}

function place(anchor: HTMLElement, menu: HTMLElement, list: HTMLElement) {
  const rect = anchor.getBoundingClientRect();
  const width = document.documentElement.clientWidth;
  const below = window.innerHeight - rect.bottom - 10;
  const above = rect.top - 10;
  menu.style.minWidth = Math.min(width - 12, Math.max(rect.width, 136)) + "px";
  const desired = Math.min(320, menu.offsetHeight - list.clientHeight + list.scrollHeight);
  const up = below < desired && above > below;
  menu.style.maxHeight = Math.max(0, Math.min(320, up ? above : below)) + "px";
  menu.style.left = Math.max(6, Math.min(rect.left, width - menu.offsetWidth - 6)) + "px";
  menu.style.top = (up ? rect.top - menu.offsetHeight - 4 : rect.bottom + 4) + "px";
  menu.dataset.side = up ? "top" : "bottom";
}

export function PrecisionSelect<T extends Key>({
  "aria-label": label, id, name, required, value: controlled, defaultValue, options, onChange, placeholder,
  variant = "compact", size = "sm", searchable = options.length >= 12,
  searchPlaceholder = "搜索选项...", disabled, className = "", menuClassName = "",
}: Props<T>) {
  const listId = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [cursor, setCursor] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [local, setLocal] = useState(defaultValue);
  const value = controlled ?? local;
  useLayoutEffect(() => {
    const form = trigger.current?.form;
    if (!form || defaultValue === undefined) return;
    const reset = () => setLocal(defaultValue);
    form.addEventListener("reset", reset);
    return () => form.removeEventListener("reset", reset);
  }, [defaultValue]);
  const items = useMemo(() => options.map(normalize<T>), [options]);
  const selected = items.find((item) => item.value === value);
  const disabledControl = disabled || !items.length;
  const open = cursor !== null && !disabledControl;
  const term = searchable && open ? query.trim().toLowerCase() : "";
  const visible = term ? items.filter((item) =>
    [item.label, item.value, item.hint, item.group].some((s) => s != null && String(s).toLowerCase().includes(term))
  ) : items;
  const first = visible.findIndex((item) => !item.disabled);
  const active = cursor != null && visible[cursor] && !visible[cursor].disabled ? cursor : first;
  const activeId = active === -1 ? undefined : listId + "-" + active;
  const close = useCallback((restore = true) => {
    setCursor(null);
    setQuery("");
    if (restore) trigger.current?.focus({ preventScroll: true });
  }, []);

  useLayoutEffect(() => {
    if (disabledControl) close(false);
  }, [disabledControl, close]);

  function show() {
    if (disabledControl) return;
    setQuery("");
    setCursor(selected && !selected.disabled ? items.indexOf(selected) : first);
  }

  function choose(index: number) {
    const item = visible[index];
    if (!item || item.disabled || trigger.current?.matches(":disabled")) return;
    close();
    if (item.value === value) return;
    if (controlled === undefined) setLocal(item.value);
    onChange?.(item.value);
  }

  useLayoutEffect(() => {
    const box = menu.current;
    const anchor = trigger.current;
    const rows = list.current;
    if (!open || !box || !anchor || !rows) return;
    // The browser top layer clears dialog stacking contexts above the portal's base z-index.
    box.showPopover?.();
    const position = () => {
      if (!anchor.getClientRects().length || anchor.matches(":disabled")) return close(false);
      place(anchor, box, rows);
    };
    position();
    (search.current ?? rows).focus({ preventScroll: true });
    const outside = (event: Event) => {
      const target = event.target as Node;
      if (!box.contains(target) && !anchor.contains(target)) close(false);
    };
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape" || composing(event)) return;
      event.preventDefault();
      event.stopPropagation();
      close();
    };
    const resize = new ResizeObserver(position);
    resize.observe(anchor);
    resize.observe(box);
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    window.addEventListener("keydown", escape, true);
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("focusin", outside, true);
    return () => {
      resize.disconnect();
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
      window.removeEventListener("keydown", escape, true);
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("focusin", outside, true);
    };
  }, [open, searchable, close]);

  useLayoutEffect(() => {
    if (open && activeId) document.getElementById(activeId)?.scrollIntoView({ block: "nearest" });
  }, [open, activeId, term]);

  function keyDown(event: KeyboardEvent) {
    const { key } = event;
    if (event.nativeEvent && composing(event.nativeEvent)) return;
    if (key === "Tab") {
      if (open) close();
      return;
    }
    if (key === " " && query && event.target === search.current) return;
    if (!["ArrowUp", "ArrowDown", "Enter", " ", "Escape", "Home", "End"].includes(key)) return;
    if (!open && key === "Escape") return;
    event.preventDefault();
    event.stopPropagation();
    if (key === "Escape") return close();
    if (key === "Home") return setCursor(first);
    if (key === "End") return setCursor(visible.findLastIndex((item) => !item.disabled));
    if (!open) return show();
    if (key === "Enter" || key === " ") return choose(active);
    const step = key === "ArrowUp" ? -1 : 1;
    let next = active + step;
    while (visible[next]?.disabled) next += step;
    setCursor(visible[next] ? next : active);
  }

  const empty = placeholder && value === "";
  const caption = empty ? placeholder : selected?.label ?? (value === "" ? "待更新" : String(value));
  return (
    <>
      <button
        ref={trigger}
        id={id}
        type="button"
        aria-label={label}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        data-select-value={String(value)}
        data-variant={variant}
        data-size={size}
        disabled={disabledControl}
        className={`${styles.trigger} font-mono-num ${className}`}
        onClick={() => open ? close() : show()}
        onKeyDown={keyDown}
        onBlur={(event) => {
          // Moving into the menu stays within the owning dialog's focus scope.
          if (event.relatedTarget instanceof Node && menu.current?.contains(event.relatedTarget)) event.stopPropagation();
        }}
      >
        <span className={`truncate ${empty ? "text-ink2" : ""}`}>{caption}</span>
        <ChevronDown size={13} aria-hidden className={styles.chevron} />
      </button>
      {name && <input type="hidden" name={name} value={value} disabled={disabledControl} />}
      {required && value === "" && (
        // Hidden form values do not participate in native constraint validation.
        <input
          className="sr-only"
          tabIndex={-1}
          aria-hidden="true"
          required
          disabled={disabledControl}
          value=""
          onChange={() => {}}
          onInvalid={(event) => {
            event.preventDefault();
            const field = event.currentTarget;
            if (!field.form || field.form.querySelector("input:invalid, textarea:invalid") === field) show();
          }}
        />
      )}
      {open && createPortal(
        <div
          ref={menu}
          popover="manual"
          onKeyDown={keyDown}
          onFocus={(event) => event.stopPropagation()}
          className={`${styles.menu} fixed z-[120] rounded-card p-1 font-mono-num text-xs ${menuClassName}`}
        >
          {searchable && (
            <div className={styles.search}>
              <Search aria-hidden size={14} />
              <input
                ref={search}
                role="combobox"
                aria-label={searchPlaceholder}
                aria-expanded
                aria-controls={listId}
                aria-autocomplete="list"
                aria-activedescendant={activeId}
                placeholder={searchPlaceholder}
                value={query}
                onChange={(event) => { setQuery(event.target.value); setCursor(-1); }}
              />
            </div>
          )}
          <div
            ref={list}
            id={listId}
            role="listbox"
            aria-label={label ?? caption}
            aria-required={required}
            aria-activedescendant={searchable ? undefined : activeId}
            tabIndex={-1}
            className={styles.list}
          >
            {!visible.length && <div role="status" className="p-3 text-center text-ink2">无匹配项</div>}
            {visible.map((item, i) => {
              const checked = item.value === value;
              const highlighted = i === active || checked;
              return (
                <Fragment key={item.value}>
                  {item.group && item.group !== visible[i - 1]?.group && (
                    <div className="px-2 pb-1 pt-2 font-sans text-[10px] text-ink2">{item.group}</div>
                  )}
                  <div
                    id={listId + "-" + i}
                    role="option"
                    data-value={String(item.value)}
                    aria-selected={checked}
                    aria-disabled={item.disabled}
                    data-active={i === active}
                    className={`${styles.option} ${highlighted ? "bg-optic/10 text-optic font-medium" : ""}`}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => choose(i)}
                  >
                    <span>{item.label}</span>
                    {item.hint && <span className={styles.hint}>{item.hint}</span>}
                    {checked && <Check size={14} aria-hidden className="shrink-0" />}
                  </div>
                </Fragment>
              );
            })}
          </div>
        </div>, trigger.current?.closest('[role="dialog"], dialog') ?? document.body
      )}
    </>
  );
}
