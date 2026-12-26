import type { WorkstationView } from "@/types/core";
import { validTicker, viewToPath, VIEW_TO_PATH } from "./routes";

export type PageQuery = Record<string, string | string[] | undefined>;
export type LegacyRouteName = "plan" | "echelon" | "atlas" | "intel" | "research" | "replay";

function toParams(input: PageQuery | URLSearchParams): URLSearchParams {
  if (input instanceof URLSearchParams) return new URLSearchParams(input);
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(input)) {
    if (Array.isArray(value)) {
      for (const v of value) if (v != null) params.append(key, v);
    } else if (value != null) {
      params.set(key, value);
    }
  }
  return params;
}

function queryPath(path: string, params: URLSearchParams) {
  return path + (params.size ? "?" + params : "");
}

function cleanCnTicker(raw: string | null): string | null {
  const sym = raw?.trim().toUpperCase() ?? "";
  return validTicker(sym, "CN_A") ? sym : null;
}

/**
 * Deterministic server-side redirect target builder for the 6 retired A-share routes:
 * - /plan?...      -> /trade?tab=plan&...
 * - /echelon?...   -> /theme?panel=echelon&...
 * - /atlas?...     -> /theme?panel=atlas&...
 * - /intel?...     -> /agent?tab=feed|kol&...
 * - /research?...  -> /?symbol=X or /
 * - /replay?...    -> /?symbol=X or /
 */
export function buildLegacyRedirectUrl(route: LegacyRouteName, input: PageQuery | URLSearchParams): string {
  const incoming = toParams(input);
  switch (route) {
    case "plan": {
      const next = new URLSearchParams();
      next.set("tab", "plan");
      for (const [k, v] of incoming.entries()) {
        if (k === "tab") continue;
        next.append(k, v);
      }
      return queryPath("/trade", next);
    }
    case "echelon": {
      const next = new URLSearchParams();
      next.set("panel", "echelon");
      for (const [k, v] of incoming.entries()) {
        if (k === "panel") continue;
        next.append(k, v);
      }
      return queryPath("/theme", next);
    }
    case "atlas": {
      const next = new URLSearchParams();
      next.set("panel", "atlas");
      for (const [k, v] of incoming.entries()) {
        if (k === "panel") continue;
        next.append(k, v);
      }
      return queryPath("/theme", next);
    }
    case "intel": {
      const next = new URLSearchParams();
      const rawTab = (incoming.get("tab") ?? incoming.get("mode") ?? "").toLowerCase();
      next.set("tab", rawTab === "kol" ? "kol" : "feed");
      const sym = cleanCnTicker(incoming.get("symbol"));
      if (sym) next.set("symbol", sym);
      const q = incoming.get("q")?.trim();
      if (q) next.set("q", q.slice(0, 80));
      return queryPath("/agent", next);
    }
    case "research": {
      const sym = cleanCnTicker(incoming.get("symbol"));
      return sym ? "/?symbol=" + encodeURIComponent(sym) : "/";
    }
    case "replay": {
      const sym = cleanCnTicker(incoming.get("symbol") ?? incoming.get("focus"));
      return sym ? "/?symbol=" + encodeURIComponent(sym) : "/";
    }
  }
}

const RETIRED_AGENT_MODES = new Set(["study", "library", "methods", "memory"]);

/**
 * Redirects retired personal-research modes (/agent?mode=study|library|methods|memory -> /agent)
 * and normalizes legacy /agent?mode=feed|kol|brief|briefs to /agent?tab=...
 */
export function legacyAgentRedirectUrl(input: PageQuery | URLSearchParams): string | null {
  const incoming = toParams(input);
  const mode = (incoming.get("mode") ?? "").toLowerCase();
  if (!mode) return null;
  if (RETIRED_AGENT_MODES.has(mode)) return "/agent";
  if (mode === "feed" || mode === "kol") {
    const next = new URLSearchParams({ tab: mode });
    const sym = cleanCnTicker(incoming.get("symbol"));
    if (sym) next.set("symbol", sym);
    const q = incoming.get("q")?.trim();
    if (q) next.set("q", q.slice(0, 80));
    return queryPath("/agent", next);
  }
  if (mode === "brief" || mode === "briefs") {
    return "/agent?tab=briefs";
  }
  return null;
}

/**
 * Redirects retired /review?tab=ledger -> /trade and /review?tab=clips -> /review.
 */
export function legacyReviewRedirectUrl(input: PageQuery | URLSearchParams): string | null {
  const tab = (toParams(input).get("tab") ?? "").toLowerCase();
  if (tab === "ledger") return "/trade";
  if (tab === "clips") return "/review";
  return null;
}

// Single-page bookmarks used ?view=... with the same filters, date and symbol as the page.
const LEGACY_VIEW_ROUTES: Record<LegacyRouteName, WorkstationView> = {
  plan: "trade",
  echelon: "theme",
  atlas: "theme",
  intel: "agent",
  research: "watch",
  replay: "watch",
};

export function legacyBookmark(input: URLSearchParams) {
  const name = input.get("view");
  if (!name) return null;
  const params = new URLSearchParams(input);
  params.delete("view");
  if (Object.hasOwn(VIEW_TO_PATH, name)) {
    const view = name as WorkstationView;
    return { view, params, path: queryPath(viewToPath(view), params) };
  }
  if (Object.hasOwn(LEGACY_VIEW_ROUTES, name)) {
    const legacy = name as LegacyRouteName;
    const path = buildLegacyRedirectUrl(legacy, params);
    const parsed = new URL(path, "http://localhost");
    return { view: LEGACY_VIEW_ROUTES[legacy], params: parsed.searchParams, path };
  }
  return null;
}
