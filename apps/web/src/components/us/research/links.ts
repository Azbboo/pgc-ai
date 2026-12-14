import type { ApiIssuer } from "@pgc-ai/api-contract";
import { isLocalDay } from "@/lib/decisionSource";

export const zones = [
  ["chart", "核心正股"],
  ["directory", "证券目录"],
  ["financials", "财报研究"],
  ["world", "全球观察"],
  ["studies", "计划核验"],
] as const;
export type Zone = (typeof zones)[number][0];

export function stocks(zone: Zone, us = "", cn = "", accession = "") {
  const p = new URLSearchParams();
  if (zone !== "chart") p.set("zone", zone);
  if (us) p.set("us", us);
  if (cn) p.set("cn", cn);
  if (accession) p.set("filing", accession);
  return "/us/stocks" + (p.size ? "?" + p : "");
}

export function filingPage(symbol: string, at = "", accession = "") {
  const path = stocks("financials", symbol, "", accession);
  return at ? path + "&bj=" + encodeURIComponent(beijing(at).replace(" ", "T")) : path;
}

export function filingRequest(symbol: string, at = "", accession = "") {
  const params = new URLSearchParams();
  if (at) params.set("at", at);
  if (accession) params.set("accession", accession);
  return "/us/earnings/" + encodeURIComponent(symbol) + (params.size ? "?" + params : "");
}

export function researchLocation(p: Pick<URLSearchParams, "get">) {
  const us = p.get("us")?.trim().toUpperCase() ?? "";
  const cn = p.get("cn")?.trim().toUpperCase() ?? "";
  const filing = p.get("filing") ?? "";
  return {
    us: /^[A-Z0-9][A-Z0-9.:-]{0,15}$/.test(us) ? us : "",
    cn: /^\d{6}\.(SH|SZ|BJ)$/.test(cn) ? cn : "",
    filing: /^\d{10}-\d{2}-\d{6}$/.test(filing) ? filing : "",
    zone: zones.find(([z]) => z === p.get("zone"))?.[0] ?? "chart",
  };
}
export const accessLabel: Record<ApiIssuer["access"], string> = {
  core: "核心池",
  eod: "可查收盘",
  directory: "仅目录",
};
export const tone = (n?: number | null) =>
  n && Number.isFinite(n) ? (n > 0 ? "text-up" : "text-down") : "text-ink2";
export const issuerUrl = (cik: string) => "https://www.sec.gov/edgar/browse/?CIK=" + cik + "&owner=exclude";

export function beijing(instant?: string | null) {
  if (!instant || !/(?:Z|[+-]\d{2}:?\d{2})$/.test(instant)) return "";
  const n = Date.parse(instant);
  return Number.isFinite(n) ? new Date(n + 8 * 3600_000).toISOString().slice(0, 19).replace("T", " ") : "";
}

export function beijingInstant(local: string) {
  if (!isLocalDay(local.slice(0, 10)) || !/^T([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$/.test(local.slice(10)))
    return "";
  const n = Date.parse(local + "+08:00");
  return Number.isFinite(n) ? new Date(n).toISOString() : "";
}
