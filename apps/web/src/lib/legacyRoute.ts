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

const LEGACY_ROUTE_MAP: Record<string, LegacyRouteName> = {
  "/plan": "plan",
  "/echelon": "echelon",
  "/atlas": "atlas",
  "/intel": "intel",
  "/research": "research",
  "/replay": "replay",
};

const LEGACY_ADMIN_TARGETS: Record<string, { targetPath: string; defaultTab: string; allowedTabs?: ReadonlySet<string> }> = {
  "/admin/activity": { targetPath: "/admin", defaultTab: "activity" },
  "/admin/membership": {
    targetPath: "/admin/users",
    defaultTab: "plans",
    allowedTabs: new Set(["users", "plans", "codes", "ledger"]),
  },
  "/admin/ai-usage": { targetPath: "/admin/ai", defaultTab: "usage" },
  "/admin/ai-usage/models": { targetPath: "/admin/ai", defaultTab: "models" },
  "/admin/ai-usage/queue": { targetPath: "/admin/ai", defaultTab: "queue" },
  "/admin/ai-usage/quality": { targetPath: "/admin/ai", defaultTab: "quality" },
  "/admin/data/sync": { targetPath: "/admin/data", defaultTab: "sync" },
  "/admin/announcements": { targetPath: "/admin/content", defaultTab: "announcements" },
  "/admin/kol": { targetPath: "/admin/content", defaultTab: "kol" },
  "/admin/logs": { targetPath: "/admin/ops", defaultTab: "logs" },
};

function buildLegacyAdminRedirectUrlRaw(
  pathname: string,
  input: PageQuery | URLSearchParams
): string | null {
  const rule = LEGACY_ADMIN_TARGETS[pathname];
  if (!rule) return null;
  const incoming = toParams(input);
  const next = new URLSearchParams();
  const requestedTab = (incoming.get("tab") ?? "").trim().toLowerCase();
  const resolvedTab =
    rule.allowedTabs && rule.allowedTabs.has(requestedTab) ? requestedTab : rule.defaultTab;
  next.set("tab", resolvedTab);
  copyRemaining(incoming, next, new Set(["tab"]));
  return queryPath(rule.targetPath, next);
}

export function buildLegacyAdminRedirectUrl(
  pathname: string,
  input: PageQuery | URLSearchParams
): string | null {
  const raw = buildLegacyAdminRedirectUrlRaw(pathname, input);
  return raw ? normalizeLegacyTarget(raw) : null;
}

function singleStepLegacyRedirect(pathname: string, params: URLSearchParams): string | null {
  const legacyRoute = LEGACY_ROUTE_MAP[pathname];
  if (legacyRoute) {
    return buildLegacyRedirectUrlRaw(legacyRoute, params);
  }
  const legacyAdmin = buildLegacyAdminRedirectUrlRaw(pathname, params);
  if (legacyAdmin) {
    return legacyAdmin;
  }
  if (pathname === "/agent") return legacyAgentRedirectUrlRaw(params);
  if (pathname === "/review") return legacyReviewRedirectUrlRaw(params);
  if (pathname === "/trade") return legacyTradeRedirectUrlRaw(params);
  return null;
}

/**
 * Normalize a redirect target to a fixed point so compound legacy queries
 * (e.g. /plan?view=trade&tab=plans or /plan?view=review&tab=clips&day=...)
 * ALWAYS resolve in a single HTTP 307 hop with zero secondary redirects.
 */
function normalizeLegacyTarget(initial: string): string {
  let current = initial;
  for (let i = 0; i < 4; i += 1) {
    const parsed = new URL(current, "http://localhost");
    const next = singleStepLegacyRedirect(parsed.pathname, parsed.searchParams);
    if (!next || next === current) break;
    current = next;
  }
  return current;
}

function buildLegacyRedirectUrlRaw(route: LegacyRouteName, input: PageQuery | URLSearchParams): string {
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

export function buildLegacyRedirectUrl(route: LegacyRouteName, input: PageQuery | URLSearchParams): string {
  return normalizeLegacyTarget(buildLegacyRedirectUrlRaw(route, input));
}

const RETIRED_AGENT_MODES = new Set(["study", "library", "methods", "memory"]);

function legacyAgentRedirectUrlRaw(input: PageQuery | URLSearchParams): string | null {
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

export function legacyAgentRedirectUrl(input: PageQuery | URLSearchParams): string | null {
  const raw = legacyAgentRedirectUrlRaw(input);
  return raw ? normalizeLegacyTarget(raw) : null;
}

function legacyReviewRedirectUrlRaw(input: PageQuery | URLSearchParams): string | null {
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

export function legacyReviewRedirectUrl(input: PageQuery | URLSearchParams): string | null {
  const raw = legacyReviewRedirectUrlRaw(input);
  return raw ? normalizeLegacyTarget(raw) : null;
}

function legacyTradeRedirectUrlRaw(input: PageQuery | URLSearchParams): string | null {
  const incoming = toParams(input);
  const tab = (incoming.get("tab") ?? "").toLowerCase();
  if (tab !== "plans") return null;
  const next = new URLSearchParams();
  next.set("tab", "plan");
  copyRemaining(incoming, next, new Set(["tab", "view"]));
  return queryPath("/trade", next);
}

export function legacyTradeRedirectUrl(input: PageQuery | URLSearchParams): string | null {
  const raw = legacyTradeRedirectUrlRaw(input);
  return raw ? normalizeLegacyTarget(raw) : null;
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
