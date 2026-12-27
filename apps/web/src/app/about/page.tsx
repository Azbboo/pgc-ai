import type { Metadata } from "next";
import { AboutLandingPage } from "@/components/about/AboutLandingPage";

export const metadata: Metadata = {
  title: "了解 PGC 看盘 · A 股专业实战交易工作台",
  description:
    "聚焦 A 股商业化看盘闭环：实盘看盘、市场全景、选股策略、AI 情报室、盘后复盘与计划账本六大核心工作台，贯通早盘竞价到盘后归因全流程。",
};

export default function AboutPage() {
  return <AboutLandingPage />;
}
