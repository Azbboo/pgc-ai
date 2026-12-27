import { NextResponse, type NextRequest } from "next/server";
import {
  buildLegacyAdminRedirectUrl,
  buildLegacyRedirectUrl,
  legacyAgentRedirectUrl,
  legacyReviewRedirectUrl,
  legacyTradeRedirectUrl,
  type LegacyRouteName,
} from "@/lib/legacyRoute";

const LEGACY_REDIRECT_PATHS: Record<string, LegacyRouteName> = {
  "/plan": "plan",
  "/echelon": "echelon",
  "/atlas": "atlas",
  "/intel": "intel",
  "/research": "research",
  "/replay": "replay",
};

const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

function parseHostCandidate(raw: string | null): { hostname: string; port: string; host: string } | null {
  const first = raw?.split(",")[0]?.trim() ?? "";
  if (!first || !/^[a-zA-Z0-9._:\-[\]]+$/.test(first)) return null;
  try {
    const parsed = new URL(`http://${first}`);
    return { hostname: parsed.hostname.toLowerCase(), port: parsed.port, host: parsed.host };
  } catch {
    return null;
  }
}

/**
 * Emit a strict same-origin HTTP 307 redirect immune to Host / X-Forwarded-Host injection:
 * - Only accepts an alternate host when BOTH the request's actual hostname and the candidate
 *   Host header are loopback hosts on the exact same port (so 127.0.0.1 stays 127.0.0.1 and
 *   localhost stays localhost under Next.js 15's NextURL normalization) OR when explicitly
 *   listed in ALLOWED_REDIRECT_HOSTS.
 * - Never reflects untrusted X-Forwarded-Host or forged Host values (e.g. evil.com).
 */
function sameOrigin307(request: NextRequest, target: string) {
  const safe =
    target.startsWith("/") &&
    !target.startsWith("//") &&
    !target.includes("\\") &&
    !/[\x00-\x1f\x7f]/.test(target)
      ? target
      : "/";

  const reqHostname = request.nextUrl.hostname.toLowerCase();
  const reqPort = request.nextUrl.port;
  const reqProto = request.nextUrl.protocol === "https:" ? "https" : "http";
  const allowedHosts = new Set(
    (process.env.ALLOWED_REDIRECT_HOSTS || "")
      .split(",")
      .map((h) => h.trim().toLowerCase())
      .filter(Boolean)
  );

  // Check Host header ONLY (never blindly reflect untrusted X-Forwarded-Host).
  const hostCandidate = parseHostCandidate(request.headers.get("host"));
  let origin = request.nextUrl.origin;
  if (hostCandidate) {
    const sameLoopback =
      LOOPBACK_HOSTS.has(reqHostname) &&
      LOOPBACK_HOSTS.has(hostCandidate.hostname) &&
      hostCandidate.port === reqPort;
    const explicitlyAllowed = allowedHosts.has(hostCandidate.host.toLowerCase());
    if (sameLoopback || explicitlyAllowed) {
      origin = `${reqProto}://${hostCandidate.host}`;
    }
  }

  return NextResponse.redirect(new URL(safe, origin), 307);
}

// Production rewrites are baked into routes-manifest at build time. Compose
// supplies the private host at start time, after the image has been built.
export function middleware(request: NextRequest) {
  const { pathname, search, searchParams } = request.nextUrl;

  if (pathname.startsWith("/api/v1/")) {
    const origin = process.env.INTERNAL_API_ORIGIN?.trim().replace(/\/$/, "");
    if (!origin) return NextResponse.next();
    return NextResponse.rewrite(`${origin}${pathname}${search}`);
  }

  const legacyRoute = LEGACY_REDIRECT_PATHS[pathname];
  if (legacyRoute) {
    return sameOrigin307(request, buildLegacyRedirectUrl(legacyRoute, searchParams));
  }

  const legacyAdminTarget = buildLegacyAdminRedirectUrl(pathname, searchParams);
  if (legacyAdminTarget) {
    return sameOrigin307(request, legacyAdminTarget);
  }

  if (pathname === "/agent") {
    const target = legacyAgentRedirectUrl(searchParams);
    if (target) return sameOrigin307(request, target);
  } else if (pathname === "/review") {
    const target = legacyReviewRedirectUrl(searchParams);
    if (target) return sameOrigin307(request, target);
  } else if (pathname === "/trade") {
    const target = legacyTradeRedirectUrl(searchParams);
    if (target) return sameOrigin307(request, target);
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    "/api/v1/:path*",
    "/plan",
    "/echelon",
    "/atlas",
    "/intel",
    "/research",
    "/replay",
    "/agent",
    "/review",
    "/trade",
    "/admin/activity",
    "/admin/membership",
    "/admin/ai-usage",
    "/admin/ai-usage/models",
    "/admin/ai-usage/queue",
    "/admin/ai-usage/quality",
    "/admin/data/sync",
    "/admin/announcements",
    "/admin/kol",
    "/admin/logs",
  ],
};
