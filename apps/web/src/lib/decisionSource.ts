import type { ApiSelectionRef } from "@pgc-ai/api-contract";

export type SavedSelection = Omit<ApiSelectionRef, "compared"> & {
  partial: boolean;
  analysis_day?: string | null;
  sector_name?: string;
  close?: number;
  basis?: string;
  peers?: {
    symbol: string;
    name: string;
    role_tag: string;
    price: number;
    pct_chg: number;
    amount_yi: number;
  }[];
};

export function readPeers(raw?: string | null, focus?: string): string[] {
  const members = raw?.split(",") ?? [];
  if (
    members.length < 2 ||
    members.length > 4 ||
    new Set(members).size !== members.length ||
    (focus && !members.includes(focus)) ||
    !members.every((s) => /^\d{6}\.(SH|SZ|BJ)$/.test(s))
  )
    return [];
  return members;
}

type Params = Pick<URLSearchParams, "get">;

export function isLocalDay(value: string) {
  return (
    /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    Number.isFinite(Date.parse(value)) &&
    new Date(value).toISOString().slice(0, 10) === value
  );
}

export function stockFromLink(params: Params) {
  const symbol = params.get("symbol")?.trim().toUpperCase() ?? "";
  return /^\d{6}\.(SH|SZ|BJ)$/.test(symbol) ? symbol : "";
}

export function sectorMinute(params?: Params) {
  const at = params?.get("at") ?? "";
  if (!/^\d{2}:[0-5]\d$/.test(at)) return "";
  return (at >= "09:30" && at <= "11:30") || (at >= "13:00" && at <= "15:00") ? at : "";
}

export function discoveryFilters(source: string, params?: Params) {
  const keys =
    source === "theme"
      ? ["sort", "horizon", "track", "tier", "metric", "order"]
      : source !== "screener"
        ? []
        : ["scene", "scope", "sort", "direction", "display"];
  const filters: Record<string, string> = {};
  for (const key of keys) {
    const value = params?.get(key);
    if (value && /^[a-z0-9_]{1,40}$/.test(value)) filters[key] = value;
  }
  const at = sectorMinute(params);
  if (source === "theme" && filters.horizon === "intraday" && at) filters.at = at;
  return filters;
}

export function reportStockHref(
  symbol: string,
  day: string | null,
  report: { key: string; revision: number }
) {
  const query = new URLSearchParams({ symbol });
  if (day) {
    query.set("day", day);
    query.set("cutoff", "1");
    query.set("source", "study");
    query.set("job", report.key);
    query.set("version", String(report.revision));
  }
  return "/research?" + query;
}

export function decisionSource(params: Params, current: string) {
  const symbol = stockFromLink(params);
  const source = params.get("source");
  const day = params.get("day") ?? "";
  if (current !== symbol || !symbol || !isLocalDay(day)) return {};
  if (source === "study") {
    const job = params.get("job") ?? "";
    const version = params.get("version") ?? "";
    if (!/^[a-f0-9]{32}$/.test(job) || !/^[1-9]\d{0,8}$/.test(version)) return {};
    return {
      sourceDay: day,
      sourceEvidence: ["研究报告第 " + version + " 版", day, symbol.slice(0, 6)].join(" · "),
      sourceHref: "/agent?" + new URLSearchParams({ mode: "study", job, version }),
    };
  }
  if (source !== "theme" && source !== "screener" && source !== "today") return {};
  const reason = (params.get("reason") ?? "").replace(/\s+/g, " ").trim().slice(0, 160);
  const origin = source === "theme" ? "板块研究" : source === "screener" ? "选股雷达" : "今日总览";
  const dated: Record<string, string> =
    params.get("observed") === day && !params.get("cutoff") ? { observed: day } : { day };
  const back = new URLSearchParams({ ...dated, ...discoveryFilters(source, params) });
  const code = params.get("sector");
  const level = params.get("level");
  if (
    code &&
    /^[\w.\p{Script=Han}·():（）+&-]{1,80}$/u.test(code) &&
    (level === "INDUSTRY" || level === "CONCEPT" || level === "SUPER")
  ) {
    back.set("sector", code);
    back.set("level", level);
  }
  const compared = source === "theme" ? readPeers(params.get("peers"), symbol) : [];
  if (compared.length) back.set("peers", compared.join(","));
  if (compared.length && back.has("sector")) back.set("panel", "detail");
  const selection: ApiSelectionRef | undefined =
    source === "theme" && !back.has("sector")
      ? undefined
      : {
          source,
          day,
          filters: discoveryFilters(source, params),
          ...(back.has("sector") && source !== "today"
            ? {
                sector: back.get("sector"),
                level: back.get("level") as ApiSelectionRef["level"],
              }
            : {}),
          ...(compared.length ? { compared } : {}),
          ...(source !== "theme" && reason ? { reason } : {}),
        };
  return {
    selection,
    sourceDay: day,
    sourceEvidence: [origin, day, symbol.slice(0, 6), reason].filter(Boolean).join(" · "),
    sourceHref:
      source === "today"
        ? "/?panel=overview"
        : "/" + source + "?" + back + (compared.length ? "#theme-stocks" : ""),
  };
}

/** Latest prices can be viewed alongside a dated selection, while back still opens its original day. */
export function latestResearch(params: Params, symbol: string) {
  const { selection, sourceDay } = decisionSource(params, symbol);
  const query = new URLSearchParams({ symbol });
  if (sourceDay && params.get("source") === "study") {
    for (const key of ["day", "source", "job", "version"]) query.set(key, params.get(key)!);
  } else if (selection) {
    for (const key of [
      "day",
      "source",
      "reason",
      "level",
      "sector",
      "peers",
      ...Object.keys(selection.filters ?? {}),
    ]) {
      const v = params.get(key);
      if (v) query.set(key, v.slice(0, 160));
    }
  }
  return "/research?" + query;
}

export function selectionHref(ref: SavedSelection, symbol: string) {
  const { day, source, sector, level, filters } = ref;
  if (source !== "theme" && source !== "screener") {
    return "/research?" + new URLSearchParams({ symbol, day, cutoff: "1" });
  }
  const params = new URLSearchParams({ day, ...discoveryFilters(source, new URLSearchParams(filters)) });
  if (sector && level) {
    params.set("sector", sector);
    params.set("level", level);
  }
  if (source === "theme") {
    params.set("panel", "detail");
    if ((ref.peers?.length ?? 0) > 1) params.set("peers", ref.peers!.map((s) => s.symbol).join(","));
  }
  return "/" + source + "?" + params + (source === "theme" ? "#theme-stocks" : "");
}
