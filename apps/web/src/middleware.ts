import { NextResponse, type NextRequest } from "next/server";

// Production rewrites are baked into routes-manifest at build time. Compose
// supplies the private host at start time, after the image has been built.
export function middleware(request: NextRequest) {
  const origin = process.env.INTERNAL_API_ORIGIN?.trim().replace(/\/$/, "");
  if (!origin) return NextResponse.next();
  const { pathname, search } = request.nextUrl;
  return NextResponse.rewrite(`${origin}${pathname}${search}`);
}

export const config = { matcher: "/api/v1/:path*" };
