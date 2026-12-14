import type { NextConfig } from "next";

const nextDistDir = process.env.NEXT_DIST_DIR?.trim();
const nextTsConfigPath = process.env.NEXT_TSCONFIG_PATH?.trim();

const nextConfig: NextConfig = {
  reactStrictMode: true,
  devIndicators: false,
  ...(nextDistDir ? { distDir: nextDistDir } : {}),
  ...(nextTsConfigPath ? { typescript: { tsconfigPath: nextTsConfigPath } } : {}),
};

export default nextConfig;
