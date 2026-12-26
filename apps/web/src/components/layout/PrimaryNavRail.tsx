"use client";

import { BookOpenText, CandlestickChart, History, ScanSearch } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { MobileNavBar } from "./MobileNavBar";
import { CN_FLIGHT_ACTS, TOOLBOX_GROUPS, resolveCnAct } from "./flightDeckModel";

const domesticTabs = CN_FLIGHT_ACTS.map((item, index) => ({
  ...item, Icon: [ScanSearch, CandlestickChart, BookOpenText, History][index],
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

export function MobileBottomNav() {
  const view = useTerminalStore((s) => s.activeView);
  const search = useSearchParams();
  return (
    <MobileNavBar
      items={domesticTabs}
      active={resolveCnAct(view, search.toString()).act}
      more={domesticLinks}
    />
  );
}
