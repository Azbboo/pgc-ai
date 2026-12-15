import type { WorkstationView } from "@/types/core";
import { isLocalDay } from "./decisionSource";
import { instrumentKey, validTicker, viewToPath, VIEW_TO_PATH } from "./routes";

export type PageQuery = Record<string, string | string[] | undefined>;

function queryPath(view: WorkstationView, params: URLSearchParams) {
  return viewToPath(view) + (params.size ? "?" + params : "");
}

// These pages have no workspace of their own. Carry only the fields the destination uses.
export function aliasTarget(_alias: "us", raw: PageQuery) {
  const single = (value: PageQuery[string]) => (typeof value === "string" ? value.trim() : "");
  const params = new URLSearchParams();
  const us = single(raw.us ?? raw.symbol).toUpperCase();
  const expiry = single(raw.expiry);
  if (validTicker(us, "US")) {
    params.set("us", us);
    if (isLocalDay(expiry)) params.set("expiry", expiry);
  }
  return queryPath("us_options", params);
}

export function legacyIntelHref(input: Pick<URLSearchParams, "get">) {
  const mode = input.get("mode")?.toLowerCase();
  if (mode !== "kol" && mode !== "feed") return null;
  const params = new URLSearchParams({ tab: mode });
  const symbol = input.get("symbol")?.toUpperCase();
  if (symbol && validTicker(symbol, "CN_A")) params.set("symbol", symbol);
  const q = input.get("q")?.trim();
  if (q) params.set("q", q.slice(0, 80));
  return queryPath("intel", params);
}

// Single-page bookmarks used ?view=... with the same filters, date and symbol as the page.
export function legacyBookmark(input: URLSearchParams) {
  const name = input.get("view");
  if (!name) return null;
  const view = name === "us" ? "us_options" : Object.hasOwn(VIEW_TO_PATH, name) ? name as WorkstationView : null;
  if (!view) return null;
  const params = new URLSearchParams(input);
  params.delete("view");
  if (instrumentKey(view) === "us" && params.has("symbol")) {
    const us = params.get("symbol")?.trim().toUpperCase();
    if (!params.has("us") && validTicker(us, "US")) params.set("us", us);
    params.delete("symbol");
  }
  return { view, params, path: queryPath(view, params) };
}
