"use client";

import { useUsMarketAccess } from "@/hooks/usePublicConfig";
import { IntentLink } from "./IntentLink";
import { useState, type Ref } from "react";
import {
  Activity, BookOpenText, CandlestickChart, ChartNoAxesCombined, GitBranch, History,
  Keyboard, Layers, Library, PanelLeftClose, PanelLeftOpen, Radar, Radio, ScanSearch, Settings,
  Sliders, WalletCards, Waypoints, type LucideIcon,
} from "lucide-react";
import { viewToPath } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { WorkstationView } from "@/types/terminal";
import { PERSONAL_RESEARCH_LINKS as libraryLinks } from "./flightDeckModel";
import { MobileNavBar } from "./MobileNavBar";
import { NavModeSwitch } from "./NavModeSwitch";
import { CN_NAV_ITEMS, US_NAV_ITEMS, type PrimaryNavIconKey, type PrimaryNavItem } from "./navItems";

const icons = {
  watch: CandlestickChart,
  trade: WalletCards,
  agent: BookOpenText,
  intel: Radio,
  screener: ScanSearch,
  theme: ChartNoAxesCombined,
  echelon: GitBranch,
  review: History,
  atlas: Layers,
  us_options: Activity,
  us_flow: Radar,
  us_lab: Sliders,
} satisfies Record<PrimaryNavIconKey, LucideIcon>;

function activeSection(view: WorkstationView) {
  if (view === "atlas" || view === "echelon") return "theme";
  return view === "research" ? "agent" : view;
}

function RailFooter({ expanded }: { expanded: boolean }) {
  const domestic = useTerminalStore((s) => s.marketMode === "CN_A");
  const inPlan = useTerminalStore((s) => s.activeView === "plan");
  const [library, setLibrary] = useState(false);
  const toggleNavRail = useTerminalStore((s) => s.toggleNavRail);
  const openSettings = useTerminalStore((s) => s.setSettingsModalOpen);
  const openHelp = useTerminalStore((s) => s.setShortcutsHelpOpen);
  const ExpandIcon = expanded ? PanelLeftClose : PanelLeftOpen;
  const expandLabel = expanded ? "收起导航栏" : "展开导航栏";
  const action = `flex h-8 items-center rounded-md text-xs hover:bg-subtle hover:text-ink1 ${
    expanded ? "gap-2.5 px-2.5" : "justify-center"
  }`;

  return (
    <div className="flex shrink-0 flex-col gap-1 border-t border-hairline p-2 text-ink2">
      {domestic && (
        <>
          <IntentLink href="/plan" title="今日预案" aria-label="今日预案" aria-current={inPlan ? "page" : undefined} className={action + (inPlan ? " !text-optic" : "")}>
            <BookOpenText size={18} />{expanded && "今日预案"}
          </IntentLink>
          <button type="button" aria-expanded={library} aria-label="个人投研库" title="个人投研库"
            className={action} onClick={() => setLibrary(!library)}>
            <Library size={18} />{expanded && "个人投研库"}
          </button>
          {library && libraryLinks.map(({ href, label }) => (
            <IntentLink key={href} href={href} title={label} onClick={() => setLibrary(false)}
              className="rounded py-1 text-center text-[11px] hover:bg-subtle hover:text-ink1">
              {label}
            </IntentLink>
          ))}
        </>
      )}
      <NavModeSwitch
        className={expanded
          ? action
          : "flex h-11 flex-col items-center justify-center gap-1 rounded-md text-[11px] text-optic hover:bg-subtle"}
      >
        {expanded ? "切换时间轨" : "时间轨"}
      </NavModeSwitch>
      <button
        type="button"
        className={action}
        onClick={() => openHelp(true)}
        aria-label="查看全部快捷键"
        title="查看全部快捷键 (?)"
      >
        <Keyboard size={18} />
        {expanded && <>快捷键<span className="pgc-kbd ml-auto">?</span></>}
      </button>
      <button
        type="button"
        className={action}
        onClick={() => openSettings(true)}
        title="看盘偏好设置"
        aria-label="看盘偏好设置"
      >
        <Settings size={18} />
        {expanded && "偏好设置"}
      </button>
      <button
        type="button"
        className={action}
        onClick={toggleNavRail}
        aria-expanded={expanded}
        aria-label={expandLabel}
        title={expandLabel}
      >
        <ExpandIcon size={18} />
        {expanded && "收起导航"}
      </button>
    </div>
  );
}

export function ClassicDesktopRail({ tabToolsRef }: { tabToolsRef?: Ref<HTMLDivElement> }) {
  const domestic = useTerminalStore((s) => s.marketMode === "CN_A");
  const current = useTerminalStore((s) => activeSection(s.activeView));
  const expanded = useTerminalStore((s) => s.navRailExpanded);
  const { canAccessUsMarket } = useUsMarketAccess();
  const items = domestic || !canAccessUsMarket ? CN_NAV_ITEMS : US_NAV_ITEMS;

  return (
    <aside
      data-tour="nav-rail"
      aria-label="主视图导航栏"
      className={`pgc-classic-rail desk-scroll hidden shrink-0 flex-col overflow-y-auto border-r border-hairline bg-rail transition-[width] duration-150 md:sticky md:top-11 md:flex md:max-h-[calc(100dvh-44px)] lg:static lg:max-h-none ${
        expanded ? "w-[168px]" : "w-[64px]"
      }`}
    >
      <nav aria-label="工作台视图" className="flex flex-auto flex-col gap-1 px-1.5 py-3">
        {items.map((item, index) => {
          const active = current === item.id;
          const Icon = icons[item.iconKey];
          return (
            <div key={item.id}>
              {domestic && index > 0 && item.group !== items[index - 1].group && (
                <div className="mx-3 my-2 h-px bg-hairline" />
              )}
              <IntentLink
                href={viewToPath(item.id)}
                title={`${item.label} (快捷键 ${item.keyHint})`}
                aria-label={item.label}
                aria-current={active ? "page" : undefined}
                aria-keyshortcuts={item.keyHint}
                className={`relative flex items-center rounded-md transition-colors ${
                  expanded ? "gap-2.5 px-2.5 py-2 text-[13px]" : "flex-col gap-1 px-1 py-2.5 text-[11.5px] leading-tight"
                } ${
                  active
                    ? "bg-[var(--control-selected)] font-semibold text-optic"
                    : "text-ink2 hover:bg-subtle hover:text-ink1"
                }`}
              >
                {active && (
                  <span aria-hidden className="absolute inset-y-[24%] left-0 w-[2.5px] rounded-r-full bg-optic" />
                )}
                <Icon aria-hidden strokeWidth={1.8} size={20} className="shrink-0" />
                <span className="truncate">{expanded ? item.label : item.shortLabel}</span>
                {expanded && <span className="pgc-kbd ml-auto">{item.keyHint}</span>}
              </IntentLink>
            </div>
          );
        })}
      </nav>
      <div ref={tabToolsRef} className={`pgc-tab-tools ${expanded ? "is-expanded" : ""}`} />
      <RailFooter expanded={expanded} />
    </aside>
  );
}

function mobileLink(item: PrimaryNavItem) {
  return { ...item, href: viewToPath(item.id), Icon: icons[item.iconKey] };
}

const cnOrder = ["watch", "theme", "trade", "agent"];
const cnTabs = cnOrder.flatMap((id) => CN_NAV_ITEMS.filter((item) => item.id === id).map(mobileLink));
const cnMore = [
  { label: "今日预案", href: "/plan", Icon: BookOpenText },
  ...libraryLinks,
  { label: "强弱回放", href: "/replay", Icon: Waypoints },
  ...CN_NAV_ITEMS.filter((item) => !cnOrder.includes(item.id)).map(mobileLink),
];
const usTabs = US_NAV_ITEMS.filter((item) => item.id !== "us_review").map(mobileLink);
const usMore = US_NAV_ITEMS.filter((item) => item.id === "us_review").map(mobileLink);

export function ClassicMobileBottomNav() {
  const domestic = useTerminalStore((s) => s.marketMode === "CN_A");
  const { canAccessUsMarket } = useUsMarketAccess();
  const active = useTerminalStore((s) => activeSection(s.activeView));
  return (
    <MobileNavBar
      items={domestic || !canAccessUsMarket ? cnTabs : usTabs}
      active={active}
      more={domestic || !canAccessUsMarket ? cnMore : usMore}
    />
  );
}
