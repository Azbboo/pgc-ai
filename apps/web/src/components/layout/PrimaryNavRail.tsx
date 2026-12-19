"use client";

import { Activity, BookOpenText, CandlestickChart, History, Radar, ScanSearch, Sliders } from "lucide-react";
import { useSearchParams } from "next/navigation";
import type { Ref } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { ClassicDesktopRail, ClassicMobileBottomNav } from "./ClassicNavRail";
import { MobileNavBar } from "./MobileNavBar";
import { CN_FLIGHT_ACTS, US_FLIGHT_ACTS, TOOLBOX_GROUPS, resolveCnAct } from "./flightDeckModel";

export function PrimaryNavRail({ tabToolsRef }: { tabToolsRef?: Ref<HTMLDivElement> }) {
  const navMode = useTerminalStore((s) => s.navMode);
  return navMode === "classic" ? <ClassicDesktopRail tabToolsRef={tabToolsRef} /> : null;
}

export function MobileBottomNav() {
  const navMode = useTerminalStore((s) => s.navMode);
  return navMode === "classic" ? <ClassicMobileBottomNav /> : <FlightMobileBottomNav />;
}

const domesticTabs = CN_FLIGHT_ACTS.map((item, index) => ({
  ...item, Icon: [ScanSearch, CandlestickChart, BookOpenText, History][index],
}));
const usTabs = US_FLIGHT_ACTS.slice(0, 4).map((item, index) => ({
  ...item, Icon: [Activity, Radar, Sliders, CandlestickChart][index],
}));
const domesticLinks = [
  { label: "今日预案", href: "/plan" },
  { label: "我的交易", href: "/trade" },
  { label: "市场主线", href: "/theme" },
  { label: "连板梯队", href: "/echelon" },
  { label: "选股雷达", href: "/screener?mode=radar" },
  { label: "AI 精选", href: "/agent" },
  { label: "市场情报", href: "/intel" },
  { label: "策略进化", href: "/screener?mode=evolution" },
  { label: "每日简报", href: "/agent?tab=briefs" },
  ...TOOLBOX_GROUPS.flatMap((group) => group.items),
];

function FlightMobileBottomNav() {
  const domestic = useTerminalStore((s) => s.marketMode === "CN_A");
  const view = useTerminalStore((s) => s.activeView);
  const search = useSearchParams();
  return (
    <MobileNavBar
      items={domestic ? domesticTabs : usTabs}
      active={domestic ? resolveCnAct(view, search.toString()).act : view}
      more={domestic ? domesticLinks : US_FLIGHT_ACTS.slice(4)}
    />
  );
}
