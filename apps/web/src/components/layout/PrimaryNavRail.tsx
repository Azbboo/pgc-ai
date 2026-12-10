"use client";

import Link from "next/link";
import {
  Activity,
  Bot,
  CandlestickChart,
  ClipboardList,
  Flame,
  GitBranch,
  Keyboard,
  Layers,
  PanelLeftClose,
  PanelLeftOpen,
  Radar,
  Settings,
  Sliders,
  Target,
} from "lucide-react";
import { viewToPath } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { CN_NAV_ITEMS, US_NAV_ITEMS, type PrimaryNavIconKey } from "./navItems";

function NavRailIcon({ iconKey, className }: { iconKey: PrimaryNavIconKey; className?: string }) {
  switch (iconKey) {
    case "watch":
      return <CandlestickChart className={className} />;
    case "agent":
      return <Bot className={className} />;
    case "screener":
      return <Target className={className} />;
    case "theme":
      return <Flame className={className} />;
    case "echelon":
      return <GitBranch className={className} />;
    case "review":
      return <ClipboardList className={className} />;
    case "atlas":
      return <Layers className={className} />;
    case "us_options":
      return <Activity className={className} />;
    case "us_flow":
      return <Radar className={className} />;
    case "us_lab":
      return <Sliders className={className} />;
  }
}

/**
 * Collapsible left vertical navigation rail for the desktop terminal (`54px` icon rail <-> `168px` expanded menu).
 */
export function PrimaryNavRail() {
  const marketMode = useTerminalStore((s) => s.marketMode);
  const activeView = useTerminalStore((s) => s.activeView);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const navRailExpanded = useTerminalStore((s) => s.navRailExpanded);
  const toggleNavRail = useTerminalStore((s) => s.toggleNavRail);
  const setSettingsModalOpen = useTerminalStore((s) => s.setSettingsModalOpen);
  const setShortcutsHelpOpen = useTerminalStore((s) => s.setShortcutsHelpOpen);

  const items = marketMode === "US" ? US_NAV_ITEMS : CN_NAV_ITEMS;

  return (
    <aside
      aria-label="主视图导航栏"
      className={`hidden shrink-0 flex-col justify-between border-r border-hairline bg-rail transition-[width] duration-150 md:sticky md:top-11 md:flex md:h-[calc(100vh-44px)] lg:static lg:h-auto ${
        navRailExpanded ? "w-[168px]" : "w-[54px]"
      }`}
    >
      <nav aria-label="工作台视图" className="flex flex-1 flex-col gap-0.5 overflow-y-auto px-1 py-2">
        {items.map((item, idx) => {
          const active = activeView === item.id;
          const prevGroup = idx > 0 ? items[idx - 1]?.group : undefined;
          const showGroupDivider = marketMode === "CN_A" && idx > 0 && item.group !== prevGroup;
          return (
            <div key={item.id}>
              {showGroupDivider && <div className="mx-2 my-1.5 h-px bg-hairline" />}
              <Link
                href={viewToPath(item.id)}
                onClick={() => setActiveView(item.id)}
                title={`${item.label} (快捷键 ${item.keyHint})`}
                aria-current={active ? "page" : undefined}
                className={`group relative flex rounded-lg transition-colors ${
                  navRailExpanded
                    ? "items-center justify-between gap-2 px-2.5 py-2"
                    : "flex-col items-center justify-center gap-0.5 px-1 py-2"
                } ${
                  active
                    ? "bg-optic/10 font-semibold text-optic"
                    : "text-ink2 hover:bg-subtle/70 hover:text-ink1"
                }`}
              >
                {active && (
                  <span className="pointer-events-none absolute inset-y-1.5 left-0 w-[2.5px] rounded-r-full bg-optic shadow-[0_0_8px_rgba(56,189,248,0.65)]" />
                )}
                <span
                  className={`flex items-center ${
                    navRailExpanded ? "min-w-0 gap-2.5" : "flex-col gap-0.5"
                  }`}
                >
                  <NavRailIcon iconKey={item.iconKey} className="h-4 w-4 shrink-0" />
                  {navRailExpanded ? (
                    <span className="truncate text-xs">{item.label}</span>
                  ) : (
                    <span className="text-[10px] leading-tight">{item.shortLabel}</span>
                  )}
                </span>
                {navRailExpanded && (
                  <span className="pgc-kbd shrink-0 text-[10px] opacity-75">{item.keyHint}</span>
                )}
              </Link>
            </div>
          );
        })}
      </nav>

      <div className="flex flex-col gap-1 border-t border-hairline p-1.5">
        <button
          type="button"
          onClick={() => setShortcutsHelpOpen(true)}
          title="查看全部快捷键 ( ? )"
          className={`flex items-center rounded-lg py-1.5 text-ink2 transition-colors hover:bg-subtle/70 hover:text-ink1 ${
            navRailExpanded ? "justify-between px-2.5 text-xs" : "justify-center"
          }`}
        >
          <span className="flex items-center gap-2">
            <Keyboard className="h-3.5 w-3.5 shrink-0" />
            {navRailExpanded && <span>快捷键</span>}
          </span>
          {navRailExpanded && <span className="pgc-kbd text-[10px]">?</span>}
        </button>

        <button
          type="button"
          onClick={() => setSettingsModalOpen(true)}
          title="看盘偏好设置"
          className={`flex items-center rounded-lg py-1.5 text-ink2 transition-colors hover:bg-subtle/70 hover:text-ink1 ${
            navRailExpanded ? "gap-2 px-2.5 text-xs" : "justify-center"
          }`}
        >
          <Settings className="h-3.5 w-3.5 shrink-0" />
          {navRailExpanded && <span>偏好设置</span>}
        </button>

        <button
          type="button"
          onClick={toggleNavRail}
          title={navRailExpanded ? "收起导航栏 ([)" : "展开导航栏 ([)"}
          aria-expanded={navRailExpanded}
          className={`flex items-center rounded-lg py-1.5 text-ink2 transition-colors hover:bg-subtle/70 hover:text-optic ${
            navRailExpanded ? "justify-between px-2.5 text-xs" : "justify-center"
          }`}
        >
          <span className="flex items-center gap-2">
            {navRailExpanded ? (
              <PanelLeftClose className="h-3.5 w-3.5 shrink-0" />
            ) : (
              <PanelLeftOpen className="h-3.5 w-3.5 shrink-0" />
            )}
            {navRailExpanded && <span>收起导航</span>}
          </span>
          {navRailExpanded && <span className="pgc-kbd text-[10px]">[</span>}
        </button>
      </div>
    </aside>
  );
}

/**
 * Mobile bottom navigation dock (`< md`) so compact screens keep full-width view content without top-bar clutter.
 */
export function MobileBottomNav() {
  const marketMode = useTerminalStore((s) => s.marketMode);
  const activeView = useTerminalStore((s) => s.activeView);
  const setActiveView = useTerminalStore((s) => s.setActiveView);

  const items = marketMode === "US" ? US_NAV_ITEMS : CN_NAV_ITEMS;

  return (
    <nav
      aria-label="移动端主视图导航"
      className="fixed inset-x-0 bottom-0 z-30 flex shrink-0 items-center justify-around overflow-x-auto border-t border-hairline bg-rail/95 px-1 py-1 backdrop-blur-md md:hidden"
    >
      {items.map((item) => {
        const active = activeView === item.id;
        return (
          <Link
            key={item.id}
            href={viewToPath(item.id)}
            onClick={() => setActiveView(item.id)}
            aria-current={active ? "page" : undefined}
            className={`relative flex min-w-[44px] flex-col items-center gap-0.5 rounded-md px-1.5 py-1 text-[10px] transition-colors ${
              active ? "font-semibold text-optic" : "text-ink2 hover:text-ink1"
            }`}
          >
            <NavRailIcon iconKey={item.iconKey} className="h-3.5 w-3.5 shrink-0" />
            <span className="whitespace-nowrap">{item.shortLabel}</span>
            {active && (
              <span className="pointer-events-none absolute inset-x-2 top-0 h-[2px] rounded-full bg-optic" />
            )}
          </Link>
        );
      })}
    </nav>
  );
}
