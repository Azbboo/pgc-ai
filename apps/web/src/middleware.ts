import { NextResponse, type NextRequest } from "next/server";
import {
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

/**
 * Emit a strict same-origin HTTP 307 redirect preserving the client's actual
 * Host/Proto (e.g. 127.0.0.1 stays 127.0.0.1; localhost stays localhost)
 * while satisfying Next.js 15 Edge Middleware's absolute Location URL requirement.
 */
function sameOrigin307(request: NextRequest, target: string) {
  const safe = target.startsWith("/") && !target.startsWith("//") && !target.includes("\\") ? target : "/";
  const rawHost = (request.headers.get("x-forwarded-host") || request.headers.get("host") || "")
    .split(",")[0]
    ?.trim();
  const rawProto = (request.headers.get("x-forwarded-proto") || request.nextUrl.protocol.replace(":", "") || "http")
    .split(",")[0]
    ?.trim();
  const proto = rawProto === "https" || rawProto === "http" ? rawProto : "http";
  const origin =
    rawHost && /^[a-zA-Z0-9._:\-[\]]+$/.test(rawHost) ? `${proto}://${rawHost}` : request.nextUrl.origin;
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
  ],
};
