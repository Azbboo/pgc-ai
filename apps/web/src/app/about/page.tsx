import type { Metadata } from "next";
import { AboutLandingPage } from "@/components/about/AboutLandingPage";

export const metadata: Metadata = {
  title: "了解 PGC看盘 · 实战交易纪律工作台",
  description:
    "聚焦 A 股主线情绪周期、09:25 集合竞价、分批止盈与结构防守、龙虎游资持仓与交易参谋闭环，兼顾美股期权高阶多市场拓展。",
};

export default function AboutPage() {
  return <AboutLandingPage />;
}
