import type { ApiSignalReview, ApiSignalSource } from "@pgc-ai/api-contract";
import { fmtPct } from "@/lib/formatters";

export type Group = ApiSignalReview["group"];
export type Settings = {
  mode: ApiSignalReview["mode"];
  horizon: 1 | 10;
  target: ApiSignalReview["target"];
  strategy: string;
  group: Group;
  offset: number;
  band: number | null;
};
export const size = 24;
export const defaults: Settings = {
  mode: "due",
  horizon: 1,
  target: "rise",
  strategy: "",
  group: "selected",
  offset: 0,
  band: null,
};
export const goals = { rise: "收涨", three: "涨幅 ≥ 3%", five: "涨幅 ≥ 5%" };
export const groups = {
  selected: "全部入选",
  hit: "达标",
  below: "未达标",
  missing: "缺档",
  missed: "漏选对照",
};
export const resultLabel = {
  new: "当日入选",
  hit: "达标",
  below: "未达标",
  missing: "缺档",
  missed: "漏选对照",
};

export function adjust(s: Settings, patch: Partial<Settings>): Settings {
  const reset = patch.mode != null || patch.horizon != null;
  const next = { ...s, ...patch };
  return {
    ...next,
    band: next.mode === "new" ? null : patch.offset != null ? s.band : (patch.band ?? null),
    strategy: reset ? "" : next.strategy,
    offset: patch.offset ?? 0,
    group:
      reset || next.mode === "new"
        ? "selected"
        : (patch.group ?? (patch.offset != null ? s.group : "selected")),
  };
}

export function signalURL(day: string, s: Settings) {
  const params = new URLSearchParams({
    day,
    mode: s.mode,
    horizon: String(s.horizon),
    target: s.target,
    group: s.group,
    offset: String(s.offset),
    limit: String(size),
  });
  if (s.band != null) params.set("band", String(s.band));
  if (s.strategy) params.set("strategy", s.strategy);
  return "/strategy/lab/signals?" + params;
}

export function ratios(data: ApiSignalReview) {
  const n = (data.hit ?? 0) + (data.below ?? 0);
  const pct = (hits: number | null | undefined, total: number) =>
    hits != null && total > 0 ? fmtPct((100 * hits) / total, 1, false) : "—";
  const universeHits = data.missed != null && data.hit != null ? data.hit + data.missed : 0;
  return {
    rated: n,
    hit: pct(data.hit, n),
    below: pct(data.below, n),
    coverage: pct(data.hit, universeHits),
    universeHits,
  };
}

export function policy(m: ApiSignalSource) {
  if (m.blocked) return "阶段保护";
  if (m.paused) return "暂停进核心";
  if (m.reduced) return "排序降权";
  return "";
}

export function changeTone(n?: number | null) {
  return !n || !Number.isFinite(n) ? "text-ink1" : n > 0 ? "text-up" : "text-down";
}

export function spread(value?: number | null, comparison?: number | null) {
  if (value == null || comparison == null || !Number.isFinite(value - comparison)) return null;
  return value - comparison;
}
