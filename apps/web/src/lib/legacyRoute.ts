import type { WorkstationView } from "@/types/core";
import { isLocalDay } from "./decisionSource";
import { instrumentKey, validTicker, viewToPath, VIEW_TO_PATH } from "./routes";

export type PageQuery = Record<string, string | string[] | undefined>;

function queryPath(view: WorkstationView, params: URLSearchParams) {
  return viewToPath(view) + (params.size ? "?" + params : "");
}

// These pages have no workspace of their own. Carry only the fields the destination uses.
export function aliasTarget(alias: "intel" | "us", raw: PageQuery) {
  const single = (value: PageQuery[string]) => (typeof value === "string" ? value.trim() : "");
  const params = new URLSearchParams();
  if (alias === "intel") {
    params.set("mode", "intel");
    const symbol = single(raw.symbol).toUpperCase();
    if (validTicker(symbol, "CN_A")) params.set("symbol", symbol);
    return queryPath("agent", params);
  }
  const us = single(raw.us ?? raw.symbol).toUpperCase();
  const expiry = single(raw.expiry);
  if (validTicker(us, "US")) {
    params.set("us", us);
    if (isLocalDay(expiry)) params.set("expiry", expiry);
  }
  return queryPath("us_options", params);
}

// Single-page bookmarks used ?view=... with the same filters, date and symbol as the page.
export function legacyBookmark(input: URLSearchParams) {
  const name = input.get("view");
  if (!name) return null;
  const view =
    name === "intel"
      ? "agent"
      : name === "us"
        ? "us_options"
        : Object.hasOwn(VIEW_TO_PATH, name)
          ? (name as WorkstationView)
          : null;
  if (!view) return null;
  const params = new URLSearchParams(input);
  params.delete("view");
  if (name === "intel") params.set("mode", "intel");
  if (instrumentKey(view) === "us" && params.has("symbol")) {
    const us = params.get("symbol")?.trim().toUpperCase();
    if (!params.has("us") && validTicker(us, "US")) params.set("us", us);
    params.delete("symbol");
  }
  return { view, params, path: queryPath(view, params) };
}
