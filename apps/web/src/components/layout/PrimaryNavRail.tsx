"use client";

import {
  CandlestickChart,
  ClipboardList,
  Compass,
  History,
  Layers,
  Network,
  Radar,
  ScanSearch,
  Sparkles,
  UserCircle2,
} from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { MobileNavBar, type MoreLink } from "./MobileNavBar";

export const MOBILE_PRIMARY_TABS = [
  { id: "watch", shortLabel: "看盘", href: "/", Icon: CandlestickChart },
  { id: "theme", shortLabel: "全景", href: "/theme", Icon: Compass },
  { id: "screener", shortLabel: "选股", href: "/screener", Icon: ScanSearch },
  { id: "trade", shortLabel: "计划账本", href: "/trade", Icon: ClipboardList },
] as const;

export const MOBILE_MORE_LINKS: readonly MoreLink[] = [
  { label: "AI 情报室", href: "/agent", Icon: Sparkles },
  { label: "盘后复盘", href: "/review", Icon: History },
  { label: "09:25 竞价", href: "/screener?mode=auction", Icon: Radar },
  { label: "连板梯队", href: "/theme?panel=echelon", Icon: Layers },
  { label: "产业全景", href: "/theme?panel=atlas", Icon: Network },
  {
    label: "K 线练盘",
    action: () => useTerminalStore.getState().openDrillModal({ mode: "random" }),
    Icon: History,
    highlight: true,
  },
  { label: "个人中心", href: "/account", Icon: UserCircle2 },
];

export function MobileBottomNav() {
  const view = useTerminalStore((s) => s.activeView);
  const hideSymbols = useTerminalStore((s) => s.hideSymbols);
  const moreLinks = hideSymbols
    ? MOBILE_MORE_LINKS.filter((item) => item.label !== "K 线练盘")
    : MOBILE_MORE_LINKS;
  return <MobileNavBar items={MOBILE_PRIMARY_TABS} active={view} more={moreLinks} />;
}
