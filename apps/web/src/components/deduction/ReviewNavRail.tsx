"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  Award,
  ChevronDown,
  Crown,
  GitBranch,
  Layers,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  ShieldAlert,
  Users,
} from "lucide-react";

export type ReviewLeftTabKey = "mainline" | "diffusion" | "flow" | "lhb" | "seats" | "noodle";

export interface ReviewNavBadges {
  maxBoard: number;
  diffusionAmbush: number;
  flowHighConf: number;
  lhbHighConf: number;
  lhbActive: number;
  brokenCount: number;
  dtCount: number;
}

interface ReviewNavRailProps {
  activeTab: ReviewLeftTabKey;
  badges: ReviewNavBadges;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onSelectTab: (tab: ReviewLeftTabKey) => void;
}

/**
 * Collapsible Left Vertical Navigation Menu Rail for `/review`「游资盘后复盘台」:
 * - Desktop (`lg+`): 162px expanded vertical menu <-> 50px compact icon rail
 * - Mobile (`< lg`): Clean single-row dropdown selector instead of wrapping tabs
 */
export function ReviewNavRail({
  activeTab,
  badges,
  collapsed,
  onToggleCollapse,
  onSelectTab,
}: ReviewNavRailProps) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const mobileRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!mobileOpen) return;
    const onOutside = (e: MouseEvent) => {
      if (mobileRef.current && !mobileRef.current.contains(e.target as Node)) {
        setMobileOpen(false);
      }
    };
    document.addEventListener("mousedown", onOutside);
    return () => document.removeEventListener("mousedown", onOutside);
  }, [mobileOpen]);

  const items: {
    key: ReviewLeftTabKey;
    label: string;
    shortLabel: string;
    icon: typeof Crown;
    activeClass: string;
    badgeText: string | null;
    badgeClass: string;
  }[] = [
    {
      key: "mainline",
      label: "主线与最高标",
      shortLabel: "主线",
      icon: Crown,
      activeClass: "border-l-up bg-up/12 text-up",
      badgeText: badges.maxBoard > 0 ? `${badges.maxBoard}板` : null,
      badgeClass: "bg-up/15 text-up",
    },
    {
      key: "diffusion",
      label: "发酵扩散图",
      shortLabel: "扩散",
      icon: GitBranch,
      activeClass: "border-l-gold bg-gold/12 text-gold",
      badgeText: badges.diffusionAmbush > 0 ? `${badges.diffusionAmbush}埋` : null,
      badgeClass: "bg-gold/15 text-gold",
    },
    {
      key: "flow",
      label: "一图看游资",
      shortLabel: "游资",
      icon: Network,
      activeClass: "border-l-gold bg-gold/12 text-gold",
      badgeText: badges.flowHighConf > 0 ? `${badges.flowHighConf}真` : null,
      badgeClass: "bg-gold/15 text-gold",
    },
    {
      key: "lhb",
      label: "龙虎榜验真",
      shortLabel: "龙虎榜",
      icon: Users,
      activeClass: "border-l-optic bg-optic/12 text-optic",
      badgeText:
        badges.lhbHighConf > 0 ? `${badges.lhbHighConf}真/${badges.lhbActive}` : null,
      badgeClass: "bg-optic/15 text-optic",
    },
    {
      key: "seats",
      label: "游资席位榜",
      shortLabel: "席位",
      icon: Award,
      activeClass: "border-l-gold bg-gold/12 text-gold",
      badgeText: "胜率",
      badgeClass: "bg-gold/15 text-gold",
    },
    {
      key: "noodle",
      label: "大面避雷",
      shortLabel: "避雷",
      icon: ShieldAlert,
      activeClass: "border-l-down bg-down/12 text-down",
      badgeText:
        badges.brokenCount > 0 || badges.dtCount > 0
          ? `${badges.brokenCount}炸/${badges.dtCount}跌`
          : null,
      badgeClass: "bg-down/15 text-down",
    },
  ];

  const current = items.find((i) => i.key === activeTab) ?? items[0];
  const CurrentIcon = current.icon;

  return (
    <>
      {/* Mobile Compact Dropdown Menu (< lg) */}
      <div
        ref={mobileRef}
        className="relative flex shrink-0 items-center justify-between border-b border-hairline bg-rail px-3 py-1.5 text-xs lg:hidden"
      >
        <button
          type="button"
          onClick={() => setMobileOpen((v) => !v)}
          className="flex items-center gap-1.5 rounded-lg border border-hairline bg-panel px-2.5 py-1 font-bold text-ink1 hover:border-optic/60"
        >
          <CurrentIcon className="h-3.5 w-3.5 text-optic" />
          <span>{current.label}</span>
          {current.badgeText && (
            <span className={`font-mono-num rounded px-1 text-[9.5px] font-bold ${current.badgeClass}`}>
              {current.badgeText}
            </span>
          )}
          <ChevronDown className={`h-3.5 w-3.5 text-ink2 transition-transform ${mobileOpen ? "rotate-180" : ""}`} />
        </button>

        <Link
          href="/atlas"
          className="flex items-center gap-1 rounded-md border border-optic/45 bg-optic/10 px-2 py-1 text-[10.5px] font-semibold text-optic"
        >
          <Layers className="h-3 w-3" />
          产业全景
          <ArrowUpRight className="h-3 w-3" />
        </Link>

        {mobileOpen && (
          <div className="absolute left-3 top-full z-40 mt-1 w-56 rounded-xl border border-hairline bg-panel p-1.5 shadow-2xl">
            {items.map((item) => {
              const Icon = item.icon;
              const active = item.key === activeTab;
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => {
                    onSelectTab(item.key);
                    setMobileOpen(false);
                  }}
                  className={`flex w-full items-center justify-between rounded-lg border-l-2 px-2.5 py-2 text-left text-[11.5px] font-semibold transition-colors ${
                    active ? item.activeClass : "border-l-transparent text-ink2 hover:bg-subtle hover:text-ink1"
                  }`}
                >
                  <span className="flex items-center gap-2">
                    <Icon className="h-3.5 w-3.5" />
                    {item.label}
                  </span>
                  {item.badgeText && (
                    <span className={`font-mono-num rounded px-1 text-[9.5px] font-bold ${item.badgeClass}`}>
                      {item.badgeText}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Desktop Collapsible Left Vertical Menu Rail (lg+) */}
      <nav
        aria-label="盘后复盘模块菜单"
        className={`hidden shrink-0 flex-col justify-between border-r border-hairline bg-rail transition-[width] duration-150 lg:flex ${
          collapsed ? "w-[50px]" : "w-[162px]"
        }`}
      >
        <div className="flex flex-col gap-1 p-1.5">
          {/* Header & Collapse Toggle */}
          <div
            className={`mb-1 flex items-center ${
              collapsed ? "justify-center" : "justify-between px-1.5"
            } py-1`}
          >
            {!collapsed && (
              <span className="text-[10px] font-bold tracking-wider text-ink3">复盘视角菜单</span>
            )}
            <button
              type="button"
              onClick={onToggleCollapse}
              title={collapsed ? "展开复盘导航菜单" : "收起为极简图标栏"}
              className="flex h-6 w-6 items-center justify-center rounded-md border border-hairline bg-panel text-ink2 transition-colors hover:border-optic/60 hover:text-optic"
            >
              {collapsed ? <PanelLeftOpen className="h-3.5 w-3.5" /> : <PanelLeftClose className="h-3.5 w-3.5" />}
            </button>
          </div>

          {items.map((item) => {
            const Icon = item.icon;
            const active = item.key === activeTab;
            return (
              <button
                key={item.key}
                type="button"
                title={collapsed ? `${item.label}${item.badgeText ? ` (${item.badgeText})` : ""}` : undefined}
                onClick={() => onSelectTab(item.key)}
                className={`group flex items-center rounded-lg border-l-2 transition-all ${
                  collapsed ? "justify-center px-0 py-2.5" : "justify-between gap-1.5 px-2 py-2"
                } ${
                  active
                    ? `${item.activeClass} font-bold shadow-xs`
                    : "border-l-transparent text-ink2 hover:bg-panel/80 hover:text-ink1"
                }`}
              >
                <span className="flex min-w-0 items-center gap-2">
                  <Icon className="h-3.5 w-3.5 shrink-0" />
                  {!collapsed && <span className="truncate text-[11.5px]">{item.label}</span>}
                </span>

                {!collapsed && item.badgeText && (
                  <span
                    className={`font-mono-num shrink-0 rounded px-1 py-0.5 text-[9px] font-bold ${item.badgeClass}`}
                  >
                    {item.badgeText}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        {/* Bottom Cross-Link to Standalone `/atlas` Panoramic Screen */}
        <div className="border-t border-hairline p-1.5">
          <Link
            href="/atlas"
            title="前往「产业全景大屏」查看全部 20 条写实拆解、地理与题材图谱"
            className={`flex items-center rounded-lg border border-optic/35 bg-optic/10 text-optic transition-colors hover:bg-optic/20 ${
              collapsed ? "justify-center py-2" : "justify-between px-2.5 py-1.5 text-[10.5px] font-bold"
            }`}
          >
            <span className="flex items-center gap-1.5">
              <Layers className="h-3.5 w-3.5 shrink-0" />
              {!collapsed && <span>产业全景</span>}
            </span>
            {!collapsed && (
              <span className="flex items-center gap-0.5 text-[9.5px] opacity-85">
                21+图
                <ArrowUpRight className="h-3 w-3" />
              </span>
            )}
          </Link>
        </div>
      </nav>
    </>
  );
}
