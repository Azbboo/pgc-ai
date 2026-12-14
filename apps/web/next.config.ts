import type { NextConfig } from "next";

const nextDistDir = process.env.NEXT_DIST_DIR?.trim();
const nextTsConfigPath = process.env.NEXT_TSCONFIG_PATH?.trim();

const nextConfig: NextConfig = {
  reactStrictMode: true,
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
