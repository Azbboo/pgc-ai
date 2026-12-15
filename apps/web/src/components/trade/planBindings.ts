import { formatPoolPatternLabel } from "@/lib/poolLabels";
import type { EntryRef, Plan } from "./journal";

export function entryName(item: EntryRef) {
  return item.id.startsWith("pool:") ? "待买预案 · " + formatPoolPatternLabel(item.source) : formatPoolPatternLabel(item.source);
}

export function resolveEntry(plans: Plan[], id: string, symbol: string) {
  const source = plans.find((p) => !p.book && p.id === id && p.symbol === symbol);
  if (!source?.bound_to) return source;
  return plans.find(
    (p) =>
      p.book &&
      p.id === source.bound_to &&
      p.symbol === source.symbol &&
      p.shared_entries?.some((e) => e.id === source.id && e.version === source.version)
  );
}

export function sameEntries(a: EntryRef[], b: EntryRef[]) {
  return a.length === b.length && a.every((k) => b.some((m) => k.id === m.id && k.version === m.version));
}

export function entryRevision(plans: Plan[]) {
  // Only the displayed instrument affects a pending selection. Quote ticks don't invalidate it.
  return JSON.stringify(
    plans
      .map((p) => [p.id, p.version, p.bound_to, p.book?.revision])
      .sort((a, b) => String(a[0]).localeCompare(String(b[0])))
  );
}
