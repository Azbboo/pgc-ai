import { viewToPath } from "@/lib/routes";
import type { WorkstationView } from "@/types/terminal";

/** Build a clean /login redirect URL preserving the user's current route, stock symbol, and prompt reason. */
export function buildLoginUrl(opts?: {
  tab?: "login" | "register";
  view?: WorkstationView;
  symbol?: string;
  reason?: string;
}): string {
  const basePath = opts?.view ? viewToPath(opts.view) : "/";
  const ret = new URLSearchParams();
  if (opts?.symbol) ret.set("symbol", opts.symbol);
  const nextPath = ret.toString() ? `${basePath}?${ret.toString()}` : basePath;

  const qs = new URLSearchParams();
  if (opts?.tab === "register") qs.set("tab", "register");
  qs.set("next", nextPath);
  if (opts?.reason) qs.set("reason", opts.reason);
  return `/login?${qs.toString()}`;
}

/** Ensure post-login redirect stays strictly on the same origin and never loops back to /login or /register. */
export function sanitizeNextUrl(raw: string | null | undefined): string {
  if (!raw || typeof raw !== "string") return "/";
  const trimmed = raw.trim();
  if (
    !trimmed.startsWith("/") ||
    trimmed.startsWith("//") ||
    trimmed.includes("\\") ||
    /[\x00-\x1f\x7f]/.test(trimmed) ||
    trimmed.startsWith("/login") ||
    trimmed.startsWith("/register")
  ) {
    return "/";
  }
  return trimmed;
}

/** Build a safe /login?next=... redirect for unauthenticated visits to /admin* preserving ?tab= and query params. */
export function buildAdminLoginRedirect(pathname: string, search?: string | URLSearchParams | null): string {
  const query =
    search instanceof URLSearchParams
      ? search.toString()
      : typeof search === "string"
        ? search.replace(/^\?/, "")
        : "";
  const candidate = query ? `${pathname}?${query}` : pathname;
  const safeNext = sanitizeNextUrl(candidate);
  const qs = new URLSearchParams();
  qs.set("next", safeNext);
  return `/login?${qs.toString()}`;
}
