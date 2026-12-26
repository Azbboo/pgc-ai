import { queryOptions } from "@tanstack/react-query";
import type { ApiCrossMarketResponse, ApiSubthemePulse } from "@pgc-ai/api-contract";
import { request } from "./httpClient";

type OverviewParams = { trade_date?: string; as_of?: string; include_members?: boolean };

export const crossMarketApi = {
  getOverview({ trade_date, as_of, include_members }: OverviewParams = {}, signal?: AbortSignal) {
    const params = new URLSearchParams();
    if (trade_date) params.set("trade_date", trade_date);
    if (as_of) params.set("as_of", as_of);
    if (include_members != null) params.set("include_members", String(include_members));
    const qs = params.size ? "?" + params : "";
    return request<ApiCrossMarketResponse>("/themes/cross-market" + qs, { signal });
  },
};

export function crossMarketQuery(tradeDate?: string, includeMembers = true) {
  return queryOptions({
    queryKey: ["theme", "cross-market", tradeDate || "latest", includeMembers],
    queryFn: async ({ signal }) => {
      const data = await crossMarketApi.getOverview({ trade_date: tradeDate, include_members: includeMembers }, signal);
      if (tradeDate && data.trade_date && data.trade_date !== tradeDate) throw Error("交易日不匹配");
      return data;
    },
    staleTime: 60_000,
    retry: false,
  });
}

export function isSubthemeCode(code?: string | null): boolean {
  return Boolean(code && /^SUB:/i.test(code.trim()));
}

const stages = {
  EARLY_IGNITION: { label: "初动潜伏", className: "border-gold/45 bg-gold/15 text-ink1" },
  FERMENTING: { label: "主线发酵", className: "border-optic/40 bg-optic/10 text-ink1" },
  CROWDED: { label: "高位拥挤", className: "border-purpleWarn/45 bg-purpleWarn/15 text-ink1" },
  NEUTRAL: { label: "轮动观察", className: "border-hairline bg-subtle text-ink1" },
};

export function subthemeStageMeta(stage?: ApiSubthemePulse["stage"]) {
  return stage && Object.hasOwn(stages, stage) ? stages[stage] : stages.NEUTRAL;
}

function target(code: string, day?: string) {
  return encodeURIComponent(code.trim()).replace(/%3A/g, ":") + (day ? "&day=" + encodeURIComponent(day) : "");
}

export function subthemeHref(code: string, day?: string) {
  return "/theme?panel=subtheme&subtheme=" + target(code.toUpperCase(), day);
}

export function clusterScreenerHref(clusterCode: string, day?: string) {
  return "/screener?mode=radar&cluster=" + target(clusterCode, day);
}

export function marketLabel(value: unknown, fallback = "") {
  if (typeof value !== "string") return fallback;
  const text = value.replace(/SUB:[A-Z0-9_-]*/gi, "").trim();
  return text && !/WAVE[12]|KPLLIB:|EARLY_LURK|\b(?:EARLY_LURK|EARLY_IGNITION|FERMENTING|CROWDED|NEUTRAL|API|JSON|WebSocket|DuckDB|Redis|Massive|Polygon|Eastmoney|Yahoo|OPRA|NaN|undefined|Infinity)\b|\[object Object\]/i.test(text)
    ? text : fallback;
}
