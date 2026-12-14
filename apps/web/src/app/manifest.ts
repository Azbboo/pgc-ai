import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "PGC-AI 私人投研工作台",
    short_name: "PGC-AI",
    description: "看盘、研究、交易计划与个人复盘",
    lang: "zh-CN",
    display: "standalone",
    start_url: "/",
    scope: "/",
    background_color: "#08090c",
    theme_color: "#0b0d12",
    icons: [
      { src: "/workspace-icon/192", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/workspace-icon/512", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/workspace-icon/512", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
    shortcuts: [
      { name: "实盘看盘", url: "/" },
      { name: "核对计划", url: "/trade?tab=plans" },
      { name: "美股期权", url: "/us/options" },
    ],
  };
}
