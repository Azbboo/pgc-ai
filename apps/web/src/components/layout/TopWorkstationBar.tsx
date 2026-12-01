"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  Bell,
  ChevronDown,
  Keyboard,
  Layers,
  LogOut,
  Moon,
  Search,
  Settings,
  Sparkles,
  Sun,
  UserCircle2,
  UserPlus,
} from "lucide-react";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { viewToPath } from "@/lib/routes";
import { useTerminalStore, useAuthStore, useRealtimeTickStore, performLocalLogout } from "@/stores/useTerminalStore";
import type { WorkstationView } from "@/types/terminal";

const VIEWS: Array<{ id: WorkstationView; label: string; keyHint: string }> = [
  { id: "watch", label: "实盘看盘", keyHint: "1" },
  { id: "screener", label: "选股入池", keyHint: "2" },
  { id: "theme", label: "题材异动", keyHint: "3" },
  { id: "echelon", label: "连板梯队", keyHint: "4" },
  { id: "review", label: "盘后复盘", keyHint: "5" },
];

export function TopWorkstationBar() {
  const activeView = useTerminalStore((s) => s.activeView);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const toggleVisualStyle = useTerminalStore((s) => s.toggleVisualStyle);
  const streamMode = useRealtimeTickStore((s) => s.streamMode);
  const setStreamMode = useRealtimeTickStore((s) => s.setStreamMode);
  const wsConnected = useRealtimeTickStore((s) => s.wsConnected);
  const sessionLabel = useRealtimeTickStore((s) => s.sessionLabel);
  const ruleAlerts = useRealtimeTickStore((s) => s.ruleAlerts);
  const setRightTab = useTerminalStore((s) => s.setRightTab);
  const setCommandPaletteOpen = useTerminalStore((s) => s.setCommandPaletteOpen);
  const setShortcutsHelpOpen = useTerminalStore((s) => s.setShortcutsHelpOpen);
  const authUser = useAuthStore((s) => s.authUser);
  const setSettingsModalOpen = useTerminalStore((s) => s.setSettingsModalOpen);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [menuOpen, setMenuOpen] = useState(false);
  const menuBoxRef = useRef<HTMLDivElement | null>(null);

  const curDay = rollingDays[dayIdx] ?? rollingDays[rollingDays.length - 1];

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (menuBoxRef.current && !menuBoxRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, []);

  const handleToggleSkin = () => {
    const nextLabel =
      visualStyle === "precision" ? "极简磨砂 · 通透呼吸" : "光学暗房 · 情绪脉搏";
    toggleVisualStyle();
    pushToast({
      title: `视觉皮肤已切换：${nextLabel}`,
      description: "支持随时在顶栏一键对比两套风格",
      tone: "info",
    });
  };

  return (
    <header className="terminal-topbar relative sticky top-0 z-30 flex h-11 w-full shrink-0 flex-nowrap items-center justify-between gap-2 overflow-visible border-b border-hairline px-3">
      {/* Signature 1.5px Ambient Market-Mood Pulse Accent Bar */}
      <div className="mood-pulse-line pointer-events-none absolute inset-x-0 top-0 h-[1.5px]" />

      {/* Left: Brand + Compact A-Share Index Strip */}
      <div className="flex shrink-0 items-center gap-2.5">
        <Link
          href="/"
          onClick={() => setActiveView("watch")}
          title="PGC · 永赚资本"
          className="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-sm font-bold tracking-tight text-ink1 transition-opacity hover:opacity-90"
        >
          <PgcBrandBadge size="sm" />
          <span className="hidden sm:inline">PGC看盘</span>
        </Link>

        {curDay && (
          <div className="hidden items-center gap-2.5 border-l border-hairline pl-2.5 text-[11px] xl:flex">
            <span className="whitespace-nowrap text-ink2">
              上证{" "}
              <b className={`font-mono-num ${curDay.shPct >= 0 ? "text-up" : "text-down"}`}>
                {curDay.shClose.toFixed(0)} {curDay.shChg}
              </b>
            </span>
            <span className="whitespace-nowrap text-ink2">
              创{" "}
              <b className={`font-mono-num ${curDay.cyPct >= 0 ? "text-up" : "text-down"}`}>
                {curDay.cyChg}
              </b>
            </span>
            <span className="hidden whitespace-nowrap text-ink2 2xl:inline">
              科50{" "}
              <b className={`font-mono-num ${curDay.kcPct >= 0 ? "text-up" : "text-down"}`}>
                {curDay.kcChg}
              </b>
            </span>
            <span className="whitespace-nowrap text-ink2">
              额 <b className="font-mono-num text-ink1">{curDay.amt}</b>
            </span>
          </div>
        )}
      </div>

      {/* Center-Left: Sleek Command Palette Trigger (游资键盘精灵 ⌘K) */}
      <button
        type="button"
        onClick={() => setCommandPaletteOpen(true)}
        title="呼出游资键盘精灵：搜股票代码/拼音 或 直达任意功能 (⌘K / /)"
        className="group flex h-7 min-w-[145px] max-w-[245px] flex-1 items-center justify-between gap-2 rounded-lg border border-hairline bg-subtle/75 px-2.5 text-xs text-ink2 transition-all duration-150 hover:border-optic/60 hover:bg-subtle hover:text-ink1 hover:shadow-sm"
      >
        <span className="flex min-w-0 items-center gap-1.5 truncate">
          <Search className="h-3.5 w-3.5 shrink-0 text-ink2 transition-colors group-hover:text-optic" />
          <span className="truncate">搜股 / 敲指令...</span>
        </span>
        <span className="pgc-kbd shrink-0">⌘K</span>
      </button>

      {/* Center-Right: Clean 5-View Switcher with Active Luminous Hairline */}
      <nav
        aria-label="主视图切换"
        className="hidden shrink-0 items-center gap-0.5 rounded-lg border border-hairline bg-subtle/70 p-0.5 md:flex"
      >
        {VIEWS.map((v) => {
          const active = activeView === v.id;
          return (
            <Link
              key={v.id}
              href={viewToPath(v.id)}
              onClick={() => setActiveView(v.id)}
              title={`快捷键 ${v.keyHint}`}
              className={`relative whitespace-nowrap rounded-md px-2.5 py-1 text-xs font-medium transition-all duration-150 ${
                active
                  ? "bg-panel font-semibold text-ink1 shadow-sm ring-1 ring-inset ring-white/10"
                  : "text-ink2 hover:bg-panel/40 hover:text-ink1"
              }`}
            >
              {v.label}
              {active && (
                <span className="pointer-events-none absolute bottom-0 left-2 right-2 h-[2px] rounded-full bg-optic shadow-[0_0_8px_rgba(56,189,248,0.65)]" />
              )}
            </Link>
          );
        })}
      </nav>

      {/* Right: Session Pulse, Dual-Skin Switcher, Theme, Shortcuts, Alerts, User */}
      <div className="flex shrink-0 items-center gap-1.5">
        <button
          type="button"
          onClick={() => setStreamMode(streamMode === "LIVE" ? "REVIEW" : "LIVE")}
          title="点击切换实时盯盘推送 / 静默浏览"
          className="hidden shrink-0 items-center gap-1.5 whitespace-nowrap rounded-md border border-hairline bg-subtle/80 px-2 py-1 text-[11px] text-ink2 transition-colors hover:text-ink1 xl:flex"
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              streamMode === "LIVE" && wsConnected ? "animate-pulse bg-up" : "bg-ink2/50"
            }`}
          />
          <span>{streamMode === "LIVE" ? sessionLabel : "静默模式"}</span>
        </button>

        {/* Live Dual-Skin Comparison Switcher (光学暗房 <-> 极简磨砂) */}
        <button
          type="button"
          onClick={handleToggleSkin}
          title="一键切换对比双视觉皮肤：光学暗房（情绪脉搏）↔ 极简磨砂（通透呼吸）"
          className={`flex h-7 items-center gap-1 whitespace-nowrap rounded-md border px-2 text-[11px] font-medium transition-all ${
            visualStyle === "frosted"
              ? "border-optic/50 bg-optic/15 text-optic"
              : "border-gold/45 bg-gold/10 text-gold hover:border-gold/70"
          }`}
        >
          {visualStyle === "precision" ? (
            <>
              <Sparkles className="h-3 w-3 shrink-0" />
              <span className="hidden lg:inline">光学暗房</span>
            </>
          ) : (
            <>
              <Layers className="h-3 w-3 shrink-0" />
              <span className="hidden lg:inline">极简磨砂</span>
            </>
          )}
        </button>

        <button
          type="button"
          onClick={() => {
            setActiveView("watch");
            setRightTab("rules");
          }}
          title="查看盯盘提醒记录"
          className={`relative flex h-7 w-7 items-center justify-center rounded-md border border-hairline bg-subtle/80 transition-colors ${
            ruleAlerts.length > 0 ? "border-gold/60 text-gold" : "text-ink2 hover:text-ink1"
          }`}
        >
          <Bell className="h-3.5 w-3.5" />
          {ruleAlerts.length > 0 && (
            <span className="font-mono-num absolute -right-1 -top-1 flex h-3.5 min-w-3.5 items-center justify-center rounded-full bg-up px-0.5 text-[9px] font-bold text-white">
              {ruleAlerts.length}
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setShortcutsHelpOpen(true)}
          title="查看全部快捷键 ( ? )"
          className="hidden h-7 w-7 items-center justify-center rounded-md border border-hairline bg-subtle/80 text-ink2 transition-colors hover:border-optic/50 hover:text-ink1 sm:flex"
        >
          <Keyboard className="h-3.5 w-3.5" />
        </button>

        <button
          type="button"
          onClick={toggleOpticTheme}
          title="切换深色 / 浅色看盘主题"
          className="flex h-7 w-7 items-center justify-center rounded-md border border-hairline bg-subtle/80 text-ink2 transition-colors hover:text-ink1"
        >
          {opticTheme === "midnight" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
        </button>

        {/* User Avatar + Settings Dropdown */}
        <div ref={menuBoxRef} className="relative">
          <button
            type="button"
            onClick={() => setMenuOpen((o) => !o)}
            className="flex h-7 items-center gap-1 rounded-md border border-hairline bg-subtle/80 px-2 text-xs text-ink1 transition-colors hover:border-optic/50"
          >
            <UserCircle2 className="h-3.5 w-3.5 text-optic" />
            <span className="hidden max-w-20 truncate sm:inline">
              {authUser ? authUser.display_name : "登录"}
            </span>
            <ChevronDown className="h-3 w-3 text-ink2" />
          </button>

          {menuOpen && (
            <div className="glass-surface pgc-pop-in absolute right-0 top-8 z-50 w-56 rounded-xl border border-line-strong p-2 text-xs">
              <div className="mb-2 grid grid-cols-2 gap-1 border-b border-hairline pb-2 md:hidden">
                {VIEWS.map((v) => (
                  <Link
                    key={v.id}
                    href={viewToPath(v.id)}
                    onClick={() => {
                      setActiveView(v.id);
                      setMenuOpen(false);
                    }}
                    className={`rounded-md py-1 text-center ${
                      activeView === v.id
                        ? "bg-optic/15 font-semibold text-optic"
                        : "bg-subtle text-ink2"
                    }`}
                  >
                    {v.label}
                  </Link>
                ))}
              </div>

              <button
                type="button"
                onClick={() => {
                  setMenuOpen(false);
                  setSettingsModalOpen(true);
                }}
                className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-ink1 hover:bg-subtle"
              >
                <Settings className="h-3.5 w-3.5 text-ink2" />
                行情源与 AI 模型设置
              </button>

              {authUser ? (
                <button
                  type="button"
                  onClick={() => {
                    void api.logout().catch(() => {});
                    performLocalLogout();
                    setMenuOpen(false);
                    pushToast({ title: "已退出当前账号", tone: "info" });
                  }}
                  className="mt-1 flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-up hover:bg-subtle"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  退出登录 ({authUser.username})
                </button>
              ) : (
                <div className="mt-1 space-y-1 border-t border-hairline pt-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      setMenuOpen(false);
                      redirectToLogin(undefined, "login");
                    }}
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left font-medium text-optic hover:bg-subtle"
                  >
                    <UserCircle2 className="h-3.5 w-3.5" />
                    账号登录（含一键演示）
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setMenuOpen(false);
                      redirectToLogin(undefined, "register");
                    }}
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-ink1 hover:bg-subtle"
                  >
                    <UserPlus className="h-3.5 w-3.5 text-gold" />
                    注册新交易账户
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
