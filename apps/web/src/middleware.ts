import { NextResponse, type NextRequest } from "next/server";
import {
  buildLegacyRedirectUrl,
  legacyAgentRedirectUrl,
  legacyReviewRedirectUrl,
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
    const target = buildLegacyRedirectUrl(legacyRoute, searchParams);
    return NextResponse.redirect(new URL(target, request.url), 307);
  }

  if (pathname === "/agent") {
    const target = legacyAgentRedirectUrl(searchParams);
    if (target) return NextResponse.redirect(new URL(target, request.url), 307);
  } else if (pathname === "/review") {
    const target = legacyReviewRedirectUrl(searchParams);
    if (target) return NextResponse.redirect(new URL(target, request.url), 307);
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
  ],
};
