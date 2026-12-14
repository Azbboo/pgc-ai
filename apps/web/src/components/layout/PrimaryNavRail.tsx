"use client";

import * as Dialog from "@radix-ui/react-dialog";
import Link from "next/link";
import type { Ref } from "react";
import {
  Activity,
  BookOpenText,
  CandlestickChart,
  ChartNoAxesCombined,
  GitBranch,
  History,
  Keyboard,
  Layers,
  PanelLeftClose,
  PanelLeftOpen,
  Radar,
  ScanSearch,
  Settings,
  Sliders,
  UserRound,
  WalletCards,
  Waypoints,
  X,
  type LucideIcon,
} from "lucide-react";
import { viewToPath } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { CN_NAV_ITEMS, US_NAV_ITEMS, type PrimaryNavIconKey } from "./navItems";

const icons = {
  watch: CandlestickChart,
  trade: WalletCards,
  agent: BookOpenText,
  screener: ScanSearch,
  theme: ChartNoAxesCombined,
  echelon: GitBranch,
  review: History,
  atlas: Layers,
  us_options: Activity,
  us_flow: Radar,
  us_lab: Sliders,
} satisfies Record<PrimaryNavIconKey, LucideIcon>;

function NavRailIcon({ iconKey, className }: { iconKey: PrimaryNavIconKey; className?: string }) {
  const Icon = icons[iconKey];
  return <Icon aria-hidden strokeWidth={1.8} className={className} />;
}

/**
 * Collapsible left vertical navigation rail for the desktop terminal (`64px` icon rail <-> `168px` expanded menu).
 */
function isCurrent(active: string, id: string) {
  return (
    active === id ||
    (id === "theme" && ["atlas", "echelon"].includes(active)) ||
    (id === "agent" && active === "research")
  );
}

export function PrimaryNavRail({ tabToolsRef }: { tabToolsRef?: Ref<HTMLDivElement> }) {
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
      className={`hidden shrink-0 flex-col justify-between bg-rail transition-[width] duration-150 md:sticky md:top-[44px] md:flex md:h-[calc(100vh-44px)] lg:static lg:h-auto ${
        navRailExpanded ? "w-[168px]" : "w-[64px]"
      }`}
    >
      <nav
        aria-label="工作台视图"
        className="desk-scroll flex flex-1 flex-col gap-1 overflow-y-auto px-1.5 py-3"
      >
        {items.map((item, idx) => {
          const active = isCurrent(activeView, item.id);
          const prevGroup = idx > 0 ? items[idx - 1]?.group : undefined;
          const showGroupDivider = marketMode === "CN_A" && idx > 0 && item.group !== prevGroup;
          return (
            <div key={item.id}>
              {showGroupDivider && <div className="mx-3 my-2 h-px bg-hairline" />}
              <Link
                href={viewToPath(item.id)}
                onClick={(e) => {
                  if (!e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) setActiveView(item.id);
                }}
                title={`${item.label} (快捷键 ${item.keyHint})`}
                aria-current={active ? "page" : undefined}
                aria-keyshortcuts={item.keyHint}
                className={`group relative flex rounded-[6px] transition-colors ${
                  navRailExpanded
                    ? "items-center justify-between gap-2 px-2.5 py-2"
                    : "flex-col items-center justify-center gap-1 px-1 py-2.5"
                } ${
                  active
                    ? "bg-[var(--control-selected)] font-semibold text-optic"
                    : "text-ink2 hover:bg-subtle/70 hover:text-ink1"
                }`}
              >
                {active && (
                  <span className="pointer-events-none absolute inset-y-[24%] left-0 w-[2.5px] rounded-r-full bg-optic" />
                )}
                <span
                  className={`flex items-center ${navRailExpanded ? "min-w-0 gap-2.5" : "flex-col gap-1"}`}
                >
                  <NavRailIcon
                    iconKey={item.iconKey}
                    className="h-5 w-5 shrink-0 transition-transform group-hover:-translate-y-px"
                  />
                  {navRailExpanded ? (
                    <span className="truncate text-[13px]">{item.label}</span>
                  ) : (
                    <span className="text-[11.5px] leading-tight">{item.shortLabel}</span>
                  )}
                </span>
                {navRailExpanded && (
                  <span className="pgc-kbd shrink-0 text-[10px] group-aria-[current=page]:text-optic">
                    {item.keyHint}
                  </span>
                )}
              </Link>
            </div>
          );
        })}
      </nav>

      <div ref={tabToolsRef} className={`pgc-tab-tools ${navRailExpanded ? "is-expanded" : ""}`} />
      <div className="flex flex-col gap-1 border-t border-hairline p-2">
        <button
          type="button"
          onClick={() => setShortcutsHelpOpen(true)}
          aria-label="查看全部快捷键"
          title="查看全部快捷键 ( ? )"
          className={`flex items-center rounded-lg py-2 text-ink2 transition-colors hover:bg-subtle/70 hover:text-ink1 ${
            navRailExpanded ? "justify-between px-2.5 text-xs" : "justify-center"
          }`}
        >
          <span className="flex items-center gap-2">
            <Keyboard className="h-[18px] w-[18px] shrink-0" />
            {navRailExpanded && <span>快捷键</span>}
          </span>
          {navRailExpanded && <span className="pgc-kbd text-[10px]">?</span>}
        </button>

        <button
          type="button"
          onClick={() => setSettingsModalOpen(true)}
          title="看盘偏好设置"
          aria-label="看盘偏好设置"
          className={`flex items-center rounded-lg py-2 text-ink2 transition-colors hover:bg-subtle/70 hover:text-ink1 ${
            navRailExpanded ? "gap-2 px-2.5 text-xs" : "justify-center"
          }`}
        >
          <Settings className="h-[18px] w-[18px] shrink-0" />
          {navRailExpanded && <span>偏好设置</span>}
        </button>

        <button
          type="button"
          onClick={toggleNavRail}
          title={navRailExpanded ? "收起导航栏 ([)" : "展开导航栏 ([)"}
          aria-expanded={navRailExpanded}
          aria-label={navRailExpanded ? "收起导航栏" : "展开导航栏"}
          className={`flex items-center rounded-lg py-2 text-ink2 transition-colors hover:bg-subtle/70 hover:text-optic ${
            navRailExpanded ? "justify-between px-2.5 text-xs" : "justify-center"
          }`}
        >
          <span className="flex items-center gap-2">
            {navRailExpanded ? (
              <PanelLeftClose className="h-[18px] w-[18px] shrink-0" />
            ) : (
              <PanelLeftOpen className="h-[18px] w-[18px] shrink-0" />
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

  const items =
    marketMode === "US"
      ? US_NAV_ITEMS.filter((item) => item.id !== "us_review")
      : CN_NAV_ITEMS.filter((item) => ["watch", "theme", "agent", "trade"].includes(item.id));
  const openSettings = useTerminalStore((s) => s.setSettingsModalOpen);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const secondaryActive = !items.some((item) => isCurrent(activeView, item.id));

  return (
    <nav
      aria-label="移动端主视图导航"
      className="pgc-mobile-nav fixed inset-x-0 bottom-0 z-30 flex shrink-0 items-center justify-around overflow-x-auto h-14 bg-rail/95 px-1 backdrop-blur-md md:hidden"
    >
      {items.map((item) => {
        const active = isCurrent(activeView, item.id);
        return (
          <Link
            key={item.id}
            href={viewToPath(item.id)}
            onClick={(e) => {
              if (!e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) setActiveView(item.id);
            }}
            aria-current={active ? "page" : undefined}
            className={`relative flex min-h-[46px] min-w-[40px] flex-1 flex-col items-center gap-1 rounded-md px-1 py-1 text-[11px] transition-colors ${
              active ? "font-semibold text-optic" : "text-ink2 hover:text-ink1"
            }`}
          >
            <NavRailIcon iconKey={item.iconKey} className="h-[18px] w-[18px] shrink-0" />
            <span className="whitespace-nowrap">{item.shortLabel}</span>
            {active && (
              <span className="pointer-events-none absolute inset-x-[30%] -top-[5px] h-[2px] rounded-full bg-optic" />
            )}
          </Link>
        );
      })}
      <Dialog.Root>
        <Dialog.Trigger
          data-mobile-menu
          className={`flex min-h-[46px] flex-1 flex-col items-center gap-1 py-1 text-[11px] data-[state=open]:text-optic ${
            secondaryActive ? "font-semibold text-optic" : "text-ink2"
          }`}
        >
          <UserRound size={18} />
          我的
        </Dialog.Trigger>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/50" />
          <Dialog.Content
            aria-describedby={undefined}
            className="pgc-pop-in fixed inset-x-0 bottom-0 z-50 max-h-[85dvh] overflow-y-auto rounded-t-2xl border-t border-hairline bg-panel px-5 pb-[max(env(safe-area-inset-bottom),24px)] pt-3 text-ink1"
          >
            <div className="mb-4 flex items-center justify-between">
              <Dialog.Title className="font-bold">我的工作台</Dialog.Title>
              <Dialog.Close aria-label="关闭菜单" className="desk-button">
                <X size={18} />
              </Dialog.Close>
            </div>
            <div className="grid grid-cols-2 gap-3 text-sm">
              {marketMode === "CN_A" && (
                <Dialog.Close asChild>
                  <Link
                    href={"/replay?focus=" + encodeURIComponent(activeSymbol)}
                    className="col-span-2 flex items-center gap-2 rounded-lg bg-[var(--control-selected)] p-3 font-semibold text-optic"
                  >
                    <Waypoints size={17} />
                    强弱回放
                  </Link>
                </Dialog.Close>
              )}
              {(marketMode === "CN_A"
                ? CN_NAV_ITEMS.filter((item) => ["screener", "review"].includes(item.id))
                : US_NAV_ITEMS.filter((item) => item.id === "us_review")
              ).map((item) => (
                <Dialog.Close key={item.id} asChild>
                  <Link
                    href={viewToPath(item.id)}
                    className="flex items-center gap-2 rounded-lg bg-subtle p-3"
                  >
                    <NavRailIcon iconKey={item.iconKey} className="h-4 w-4" />
                    {item.label}
                  </Link>
                </Dialog.Close>
              ))}
              <Dialog.Close asChild>
                <Link href="/account" className="flex items-center gap-2 rounded-lg bg-subtle p-3">
                  <UserRound size={16} />
                  个人中心
                </Link>
              </Dialog.Close>
              <Dialog.Close
                onClick={() => openSettings(true)}
                className="flex items-center gap-2 rounded-lg bg-subtle p-3"
              >
                <Settings size={16} />
                偏好设置
              </Dialog.Close>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </nav>
  );
}
