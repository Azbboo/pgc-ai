"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Bell,
  BookOpen,
  ChevronDown,
  Layers,
  LogOut,
  Moon,
  Search,
  Settings,
  ShieldCheck,
  Sparkles,
  Sun,
  UserCheck,
  UserCircle2,
  UserPlus,
} from "lucide-react";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useIntelFollows } from "@/hooks/useIntelFollows";
import { accountApi } from "@/lib/accountApi";
import { api } from "@/lib/api";
import { VIEW_LABELS } from "@/lib/routes";
import {
  performLocalLogout,
  useAuthStore,
  useRealtimeTickStore,
  useTerminalStore,
} from "@/stores/useTerminalStore";
import { AnnouncementBanner } from "./AnnouncementBanner";
import { TopBarUsIndexStrip, TopBarUsSessionPill } from "./TopBarUsStrip";

export function TopWorkstationBar() {
  const marketMode = useTerminalStore((s) => s.marketMode);
  const setMarketMode = useTerminalStore((s) => s.setMarketMode);
  const activeView = useTerminalStore((s) => s.activeView);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const setDayIdx = useTerminalStore((s) => s.setDayIdx);
  const openNotificationDrawer = useTerminalStore((s) => s.openNotificationDrawer);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const toggleVisualStyle = useTerminalStore((s) => s.toggleVisualStyle);
  const streamMode = useRealtimeTickStore((s) => s.streamMode);
  const setStreamMode = useRealtimeTickStore((s) => s.setStreamMode);
  const wsConnected = useRealtimeTickStore((s) => s.wsConnected);
  const sessionLabel = useRealtimeTickStore((s) => s.sessionLabel);
  const ruleAlerts = useRealtimeTickStore((s) => s.ruleAlerts);
  const usRuleAlerts = useRealtimeTickStore((s) => s.usRuleAlerts);
  const setCommandPaletteOpen = useTerminalStore((s) => s.setCommandPaletteOpen);
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setSettingsModalOpen = useTerminalStore((s) => s.setSettingsModalOpen);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const { data: unreadData } = useQuery({
    queryKey: ["announcements", "active", "all", authUser?.user_id ?? "guest"],
    queryFn: () => accountApi.getActiveAnnouncements(accessToken),
    enabled: Boolean(authUser && accessToken),
    staleTime: 60_000,
  });
  const { unreadCount: followUnread } = useIntelFollows();
  const unreadAnnouncements = unreadData?.unread_count ?? 0;

  const [menuOpen, setMenuOpen] = useState(false);
  const menuBoxRef = useRef<HTMLDivElement | null>(null);

  const isUs = marketMode === "US";
  const alertCount = isUs ? usRuleAlerts.length : ruleAlerts.length;
  const totalUnreadCount = alertCount + followUnread + unreadAnnouncements;
  const latestDayIdx = Math.max(0, rollingDays.length - 1);
  const isHistoricalDate = !isUs && rollingDays.length > 1 && dayIdx < latestDayIdx;
  const curDay = rollingDays[dayIdx] ?? rollingDays[rollingDays.length - 1];
  const currentViewLabel = VIEW_LABELS[activeView] || (isUs ? "期权看盘" : "实盘看盘");

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (menuBoxRef.current && !menuBoxRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, []);

  const handleSwitchMarket = (target: "CN_A" | "US") => {
    if (target === marketMode) return;
    setMarketMode(target);
    setActiveView(target === "US" ? "us_options" : "watch");
  };

  const handleToggleSkin = () => {
    const nextLabel =
      visualStyle === "precision" ? "极简磨砂 · 通透呼吸" : "光学暗房 · 情绪脉搏";
    toggleVisualStyle();
    pushToast({
      title: `视觉皮肤已切换：${nextLabel}`,
      description: "可在右上角菜单随时对比两套风格",
      tone: "info",
    });
  };

  return (
    <>
      <header className="terminal-topbar relative sticky top-0 z-30 flex h-11 w-full shrink-0 flex-nowrap items-center justify-between gap-2 overflow-visible border-b border-hairline px-3">
        <div className="mood-pulse-line pointer-events-none absolute inset-x-0 top-0 h-[1.5px]" />

        {/* Left: Market Switch Capsule + Brand + Current View + Market Index Strip */}
        <div className="flex shrink-0 items-center gap-2">
          <div
            role="group"
            aria-label="全局市场切换"
            className="flex shrink-0 items-center rounded-lg border border-hairline bg-subtle/80 p-0.5 text-[11px]"
          >
            <button
              type="button"
              onClick={() => handleSwitchMarket("CN_A")}
              className={`whitespace-nowrap rounded-md px-2 py-0.5 font-semibold transition-colors ${
                !isUs ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              A股
            </button>
            <button
              type="button"
              onClick={() => handleSwitchMarket("US")}
              className={`whitespace-nowrap rounded-md px-2 py-0.5 font-semibold transition-colors ${
                isUs ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              美股
            </button>
          </div>

          <Link
            href={isUs ? "/us/options" : "/"}
            onClick={() => setActiveView(isUs ? "us_options" : "watch")}
            title="PGC · 永赚资本"
            className="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-sm font-bold tracking-tight text-ink1 transition-opacity hover:opacity-90"
          >
            <PgcBrandBadge size="sm" />
            <span className="hidden sm:inline">{isUs ? "PGC美股" : "PGC看盘"}</span>
          </Link>

          <span className="hidden h-3.5 w-px bg-hairline sm:block" />
          <span className="hidden whitespace-nowrap text-xs font-semibold text-ink1 sm:inline">
            {currentViewLabel}
          </span>

          {isUs ? (
            <TopBarUsIndexStrip />
          ) : (
            curDay && (
              <div className="hidden items-center gap-2.5 border-l border-hairline pl-2.5 text-[11px] lg:flex">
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
                <span className="hidden whitespace-nowrap text-ink2 xl:inline">
                  科50{" "}
                  <b className={`font-mono-num ${curDay.kcPct >= 0 ? "text-up" : "text-down"}`}>
                    {curDay.kcChg}
                  </b>
                </span>
                <span className="whitespace-nowrap text-ink2">
                  额 <b className="font-mono-num text-ink1">{curDay.amt}</b>
                </span>
                {isHistoricalDate && (
                  <button
                    type="button"
                    onClick={() => setDayIdx(latestDayIdx)}
                    title="当前正在查看历史复盘日期，点击一键返回最新交易日"
                    className="font-mono-num inline-flex items-center gap-1 whitespace-nowrap rounded border border-gold/50 bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold transition-colors hover:bg-gold hover:text-slate-950"
                  >
                    <span>回溯 {curDay.iso.slice(5)}</span>
                    <span>· 回最新</span>
                  </button>
                )}
              </div>
            )
          )}
        </div>

        {/* Center: Command Palette Trigger */}
        <button
          type="button"
          onClick={() => setCommandPaletteOpen(true)}
          title={isUs ? "搜索美股核心标的或直达期权功能 (⌘K / /)" : "呼出游资键盘精灵：搜股票代码/拼音 或 直达任意功能 (⌘K / /)"}
          className="group flex h-7 min-w-[120px] max-w-[280px] flex-1 items-center justify-between gap-2 rounded-lg border border-hairline bg-subtle/75 px-2.5 text-xs text-ink2 transition-all duration-150 hover:border-optic/60 hover:bg-subtle hover:text-ink1 hover:shadow-sm"
        >
          <span className="flex min-w-0 items-center gap-1.5 truncate">
            <Search className="h-3.5 w-3.5 shrink-0 text-ink2 transition-colors group-hover:text-optic" />
            <span className="truncate">{isUs ? "搜美股 / 指令..." : "搜股 / 敲指令..."}</span>
          </span>
          <span className="pgc-kbd shrink-0">⌘K</span>
        </button>

        {/* Right: Session Pulse, Alerts, Theme, User Menu */}
        <div className="flex shrink-0 items-center gap-1.5">
          {isUs ? (
            <TopBarUsSessionPill />
          ) : (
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
          )}

          <button
            type="button"
            onClick={() => {
              const targetTab =
                alertCount > 0
                  ? "alerts"
                  : followUnread > 0
                  ? "follows"
                  : unreadAnnouncements > 0
                  ? "announcements"
                  : "alerts";
              openNotificationDrawer(targetTab);
            }}
            title="打开消息中心（盯盘提醒 / 关注动态 / 平台公告）"
            className={`relative flex h-7 w-7 items-center justify-center rounded-md border border-hairline bg-subtle/80 transition-colors ${
              totalUnreadCount > 0 ? "border-gold/60 text-gold" : "text-ink2 hover:text-ink1"
            }`}
          >
            <Bell className="h-3.5 w-3.5" />
            {totalUnreadCount > 0 && (
              <span className="font-mono-num absolute -right-1 -top-1 flex h-3.5 min-w-3.5 items-center justify-center rounded-full bg-statusDanger px-0.5 text-[9px] font-bold text-white">
                {totalUnreadCount > 99 ? "99+" : totalUnreadCount}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={toggleOpticTheme}
            title="切换深色 / 浅色看盘主题"
            className="flex h-7 w-7 items-center justify-center rounded-md border border-hairline bg-subtle/80 text-ink2 transition-colors hover:text-ink1"
          >
            {opticTheme === "midnight" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          </button>

          {!authUser && (
            <Link
              href="/about"
              className="hidden h-7 items-center gap-1 rounded-md px-2 text-xs font-medium text-ink2 transition-colors hover:bg-subtle/80 hover:text-optic md:inline-flex"
            >
              <BookOpen className="h-3.5 w-3.5" />
              <span>了解产品</span>
            </Link>
          )}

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
                <button
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    setSettingsModalOpen(true);
                  }}
                  className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-ink1 hover:bg-subtle"
                >
                  <Settings className="h-3.5 w-3.5 text-ink2" />
                  看盘偏好设置
                </button>

                <button
                  type="button"
                  onClick={() => {
                    handleToggleSkin();
                    setMenuOpen(false);
                  }}
                  className="mt-1 flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-ink1 hover:bg-subtle"
                >
                  <span className="flex items-center gap-2">
                    {visualStyle === "precision" ? (
                      <Sparkles className="h-3.5 w-3.5 text-gold" />
                    ) : (
                      <Layers className="h-3.5 w-3.5 text-optic" />
                    )}
                    切换视觉皮肤
                  </span>
                  <span className="text-[10px] text-ink2">
                    {visualStyle === "precision" ? "光学暗房" : "极简磨砂"}
                  </span>
                </button>

                <Link
                  href="/about"
                  onClick={() => setMenuOpen(false)}
                  className="mt-1 flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-ink1 hover:bg-subtle"
                >
                  <BookOpen className="h-3.5 w-3.5 text-optic" />
                  产品介绍
                </Link>

                {authUser ? (
                  <>
                    <Link
                      href="/account"
                      onClick={() => setMenuOpen(false)}
                      className="mt-1 flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-ink1 hover:bg-subtle"
                    >
                      <span className="flex items-center gap-2">
                        <UserCheck className="h-3.5 w-3.5 text-optic" />
                        个人中心
                      </span>
                      {authUser.must_change_password ? (
                        <span className="rounded bg-statusDanger/15 px-1.5 py-0.5 text-[10px] font-semibold text-statusDanger">
                          改密
                        </span>
                      ) : unreadAnnouncements > 0 ? (
                        <span className="font-mono-num rounded-full bg-statusDanger px-1.5 py-0.5 text-[10px] font-bold text-white">
                          {unreadAnnouncements}
                        </span>
                      ) : null}
                    </Link>

                    {authUser.role === "admin" && (
                      <Link
                        href="/admin"
                        onClick={() => setMenuOpen(false)}
                        className="mt-1 flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left font-medium text-gold hover:bg-subtle"
                      >
                        <ShieldCheck className="h-3.5 w-3.5" />
                        管理后台
                      </Link>
                    )}

                    <button
                      type="button"
                      onClick={() => {
                        void api.logout().catch(() => {});
                        performLocalLogout();
                        setMenuOpen(false);
                        pushToast({ title: "已退出当前账号", tone: "info" });
                      }}
                      className="mt-1 flex w-full items-center gap-2 rounded-md border-t border-hairline px-2 pt-2 pb-1.5 text-left text-statusDanger hover:bg-subtle"
                    >
                      <LogOut className="h-3.5 w-3.5" />
                      退出登录 ({authUser.username})
                    </button>
                  </>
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
                      账号登录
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
      <AnnouncementBanner />
    </>
  );
}
