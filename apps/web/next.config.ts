import type { NextConfig } from "next";

const nextDistDir = process.env.NEXT_DIST_DIR?.trim();
const nextTsConfigPath = process.env.NEXT_TSCONFIG_PATH?.trim();

const internalOrigin = (
  process.env.INTERNAL_API_ORIGIN?.trim() ||
  process.env.NEXT_PUBLIC_API_BASE_URL?.trim()?.replace(/\/api\/v1\/?$/, "") ||
  "http://127.0.0.1:8000"
).replace(/\/$/, "");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  skipMiddlewareUrlNormalize: true,
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${internalOrigin}/api/v1/:path*` }];
  },
  async headers() {
    return [{
      source: "/:path*",
      headers: [
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        { key: "X-Frame-Options", value: "SAMEORIGIN" },
      ],
    }];
  },
  devIndicators: false,
  ...(nextDistDir ? { distDir: nextDistDir } : {}),
  ...(nextTsConfigPath ? { typescript: { tsconfigPath: nextTsConfigPath } } : {}),
};

export default nextConfig;
