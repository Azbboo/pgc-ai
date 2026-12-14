"use client";

import { useCallback, useRef, useSyncExternalStore, type Dispatch, type SetStateAction } from "react";
import type { ReadingPosition } from "@/stores/readingPosition";
import { useTerminalStore } from "@/stores/useTerminalStore";

class SheetFields {
  private values = new Map<string, unknown>();
  private listeners = new Set<() => void>();
  get(key: string) {
    return this.values.get(key);
  }
  has(key: string) {
    return this.values.has(key);
  }
  set(key: string, value: unknown) {
    this.values.delete(key);
    this.values.set(key, value);
    if (this.values.size > 240) this.values.delete(this.values.keys().next().value!);
    for (const notify of this.listeners) notify();
  }
  subscribe = (notify: () => void) => {
    this.listeners.add(notify);
    return () => this.listeners.delete(notify);
  };
}

// Never serialize in-progress forms into preferences, URLs or browser storage.
const sheets = new WeakMap<ReadingPosition, SheetFields>();
function fieldsFor(sheet: ReadingPosition) {
  let fields = sheets.get(sheet);
  if (!fields) {
    fields = new SheetFields();
    sheets.set(sheet, fields);
  }
  return fields;
}

/** Only editor inputs and UI selections belong here. Never cache submit/confirmation state. */
export function useSheetField<T>(key: string, initial: T): [T, Dispatch<SetStateAction<T>>] {
  const fields = useTerminalStore((s) => fieldsFor(s.places));
  const fallback = useRef(initial);
  fallback.current = initial;
  const read = useCallback(() => fields.get(key), [fields, key]);
  const value = useSyncExternalStore(fields.subscribe, read, () => undefined);
  const write = useCallback(
    (action: SetStateAction<T>) => {
      const prior = fields.has(key) ? (fields.get(key) as T) : fallback.current;
      const next = typeof action === "function" ? (action as (prev: T) => T)(prior) : action;
      fields.set(key, next);
    },
    [fields, key]
  );
  return [fields.has(key) ? (value as T) : initial, write];
}
