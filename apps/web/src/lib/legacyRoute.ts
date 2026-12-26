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

function copyRemaining(
  incoming: URLSearchParams,
  target: URLSearchParams,
  omit: ReadonlySet<string>
) {
  for (const [k, v] of incoming.entries()) {
    if (omit.has(k)) continue;
    target.append(k, v);
  }
}

/**
 * Deterministic server-side redirect target builder for the 6 retired A-share routes:
 * - /plan?view=review&... -> /review?tab=plan&... (single-hop)
 * - /plan?...             -> /trade?tab=plan&...
 * - /echelon?...          -> /theme?panel=echelon&...
 * - /atlas?...            -> /theme?panel=atlas&...
 * - /intel?...            -> /agent?tab=feed|kol&...
 * - /research?...         -> /?symbol=X or /
 * - /replay?...           -> /?symbol=X or /
 */
export function buildLegacyRedirectUrl(route: LegacyRouteName, input: PageQuery | URLSearchParams): string {
  const incoming = toParams(input);
  switch (route) {
    case "plan": {
      const requestedView = incoming.get("view")?.trim();
      if (requestedView && Object.hasOwn(VIEW_TO_PATH, requestedView)) {
        const view = requestedView as WorkstationView;
        const next = new URLSearchParams();
        const tab = incoming.get("tab") || (view === "review" || view === "trade" ? "plan" : "");
        if (tab) next.set("tab", tab);
        copyRemaining(incoming, next, new Set(["view", "tab"]));
        return queryPath(viewToPath(view), next);
      }
      const next = new URLSearchParams();
      next.set("tab", "plan");
      copyRemaining(incoming, next, new Set(["tab", "view"]));
      return queryPath("/trade", next);
    }
    case "echelon": {
      const next = new URLSearchParams();
      next.set("panel", "echelon");
      copyRemaining(incoming, next, new Set(["panel", "view"]));
      return queryPath("/theme", next);
    }
    case "atlas": {
      const next = new URLSearchParams();
      next.set("panel", "atlas");
      copyRemaining(incoming, next, new Set(["panel", "view"]));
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
      copyRemaining(incoming, next, new Set(["tab", "mode", "view", "symbol", "q"]));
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
 * Redirects retired personal-research modes (/agent?mode=study|library|methods|memory)
 * and normalizes legacy /agent?mode=feed|kol|brief|briefs to /agent?tab=...
 * while preserving all target-consumed query parameters (symbol, day, job_id, revision, etc.).
 */
export function legacyAgentRedirectUrl(input: PageQuery | URLSearchParams): string | null {
  const incoming = toParams(input);
  const mode = (incoming.get("mode") ?? "").toLowerCase();
  if (!mode) return null;
  if (RETIRED_AGENT_MODES.has(mode)) {
    const next = new URLSearchParams();
    const jobId = (incoming.get("job_id") ?? incoming.get("job") ?? "").trim();
    const revision = (incoming.get("revision") ?? incoming.get("version") ?? "").trim();
    if (jobId) {
      next.set("tab", "briefs");
      next.set("job_id", jobId);
      if (revision) next.set("revision", revision);
    }
    copyRemaining(incoming, next, new Set(["mode", "view", "tab", "job", "job_id", "version", "revision"]));
    return queryPath("/agent", next);
  }
  if (mode === "feed" || mode === "kol") {
    const next = new URLSearchParams({ tab: mode });
    const sym = cleanCnTicker(incoming.get("symbol"));
    if (sym) next.set("symbol", sym);
    const q = incoming.get("q")?.trim();
    if (q) next.set("q", q.slice(0, 80));
    copyRemaining(incoming, next, new Set(["mode", "view", "tab", "symbol", "q"]));
    return queryPath("/agent", next);
  }
  if (mode === "brief" || mode === "briefs") {
    const next = new URLSearchParams({ tab: "briefs" });
    copyRemaining(incoming, next, new Set(["mode", "view", "tab"]));
    return queryPath("/agent", next);
  }
  return null;
}

/**
 * Redirects retired /review?tab=ledger -> /trade and /review?tab=clips -> /review
 * while preserving target-consumed query parameters such as day, date, book, or symbol.
 */
export function legacyReviewRedirectUrl(input: PageQuery | URLSearchParams): string | null {
  const incoming = toParams(input);
  const tab = (incoming.get("tab") ?? "").toLowerCase();
  if (tab === "ledger") {
    const next = new URLSearchParams();
    copyRemaining(incoming, next, new Set(["tab", "view"]));
    return queryPath("/trade", next);
  }
  if (tab === "clips") {
    const next = new URLSearchParams();
    copyRemaining(incoming, next, new Set(["tab", "view"]));
    return queryPath("/review", next);
  }
  return null;
}

/**
 * Normalizes legacy /trade?tab=plans -> /trade?tab=plan while preserving focusPlan, past, symbol, day, book, etc.
 */
export function legacyTradeRedirectUrl(input: PageQuery | URLSearchParams): string | null {
  const incoming = toParams(input);
  const tab = (incoming.get("tab") ?? "").toLowerCase();
  if (tab !== "plans") return null;
  const next = new URLSearchParams();
  next.set("tab", "plan");
  copyRemaining(incoming, next, new Set(["tab", "view"]));
  return queryPath("/trade", next);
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
