"use client";

import { BarrageTopButton } from "@/components/barrage/BarrageTopButton";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { useMarketDate } from "@/hooks/useMarketDate";
import { dayIsValid } from "@/components/theme/discoveryRoute";
import { useQuery } from "@tanstack/react-query";
import {
  Undo2,
  Bell,
  BookOpen,
  ChevronDown,
  Compass,
  Eye,
  EyeOff,
  Keyboard,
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
  UserRound,
} from "lucide-react";
import { PgcBrandMark } from "@/components/shared/PgcBrandMark";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useIntelFollows } from "@/hooks/useIntelFollows";
import { accountApi } from "@/lib/accountApi";
import { api } from "@/lib/api";
import { WindowGroupControl } from "./WorkspacePreferences";
import { MarketIndexStrip } from "./MarketIndexStrip";
import {
  performLocalLogout,
  useAuthStore,
  useRealtimeTickStore,
  useTerminalStore,
} from "@/stores/useTerminalStore";
import { useAlertSummary } from "@/components/alerts/memberAlerts";
import { useTrackingCount } from "@/hooks/useTrackingAlerts";
import { AnnouncementBanner } from "./AnnouncementBanner";
import { TopBarUsIndexStrip, TopBarUsSessionPill } from "./TopBarUsStrip";

export function TopWorkstationBar({ date }: { date: ReturnType<typeof useMarketDate> }) {
  const { day: discoveryDay, index: dayIdx, endReview } = date;
  const isHistoricalDate = Boolean(discoveryDay);
  const marketMode = useTerminalStore((s) => s.marketMode);
  const setMarketMode = useTerminalStore((s) => s.setMarketMode);
  const startOnboarding = useTerminalStore((s) => s.startOnboarding);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const openNotificationDrawer = useTerminalStore((s) => s.openNotificationDrawer);
  const privacy = useTerminalStore((s) => s.privacyMode);
  const hideIdentity = useTerminalStore((s) => s.hideIdentity);
  const hideSymbols = useTerminalStore((s) => s.hideSymbols);
  const hideResearch = useTerminalStore((s) => s.hideResearch);
  const togglePrivacy = useTerminalStore((s) => s.togglePrivacyMode);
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
  const setShortcutsHelpOpen = useTerminalStore((s) => s.setShortcutsHelpOpen);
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
  const updates = useTrackingCount();
  const personal = useAlertSummary(isUs ? "US" : "CN_A");
  const alertCount = privacy
    ? 0
    : isUs
      ? (personal.data?.unread ?? usRuleAlerts.length)
      : (personal.data?.unread ?? ruleAlerts.length) + updates;
  const totalUnreadCount = alertCount + followUnread + unreadAnnouncements;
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
    const nextLabel = visualStyle === "precision" ? "极简磨砂" : "光学暗房";
    toggleVisualStyle();
    pushToast({
      title: `已切换至${nextLabel}`,
      tone: "info",
    });
  };

  return (
    <>
      <header
        data-historical={isHistoricalDate}
        className="terminal-topbar sticky top-0 z-40 flex h-[44px] w-full shrink-0 items-center gap-2 px-2 sm:gap-4 sm:px-4 xl:gap-5"
      >
        <Link
          href={isUs ? "/us/options" : "/"}
          aria-label="返回看盘首页"
          className="pgc-wordmark flex shrink-0 items-center gap-[7px]"
        >
          <PgcBrandMark size={27} />
          <span className="hidden sm:inline">PGC</span>
        </Link>
        <div
          role="group"
          aria-label="全局市场切换"
          data-market={marketMode}
          className="pgc-exchange relative isolate flex shrink-0 rounded-lg p-[3px] text-xs text-ink2"
        >
          {(["CN_A", "US"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              onClick={() => handleSwitchMarket(mode)}
              aria-pressed={marketMode === mode}
              className="h-[22px] w-10 rounded-md font-medium transition-colors hover:text-ink1 aria-pressed:font-semibold aria-pressed:text-optic sm:w-[45px]"
            >
              {mode === "US" ? "美股" : "A股"}
            </button>
          ))}
        </div>
        {isUs ? <TopBarUsIndexStrip /> : <MarketIndexStrip days={rollingDays} index={dayIdx} />}
        <div
          className={`flex min-w-0 flex-1 items-center justify-end gap-1 sm:gap-2 ${isUs ? "" : "lg:min-w-min"}`}
        >
          <button
            type="button"
            onClick={() => (hideSymbols ? setSettingsModalOpen(true) : setCommandPaletteOpen(true))}
            title={hideSymbols ? "调整隐私遮挡" : "搜索股票或功能 (⌘K / Ctrl+K / /)"}
            aria-label={hideSymbols ? "调整隐私遮挡" : "搜索股票或功能"}
            data-open-search
            className="pgc-search group flex h-[30px] min-w-[30px] max-w-[275px] flex-1 items-center justify-center gap-2 rounded-lg border border-hairline bg-panel/75 px-1.5 text-xs text-ink2 transition-colors hover:border-optic/60 hover:text-ink1 sm:mr-1 sm:justify-start sm:px-2.5"
          >
            <Search size={15} className="shrink-0 group-hover:text-optic" />
            <span className="pgc-search-name hidden min-w-0 flex-1 truncate text-left sm:block">
              {hideSymbols ? "已隐藏股票与合约" : isUs ? "搜索美股、期权或功能" : "搜索股票、拼音或功能"}
            </span>
            <span className="pgc-search-shortcut hidden shrink-0 lg:inline">
              <kbd className="pgc-kbd">⌘ K</kbd>
            </span>
            <span className="pgc-search-name hidden whitespace-nowrap text-xs min-[390px]:inline sm:!hidden">
              搜索
            </span>
          </button>
          {isUs ? (
            <TopBarUsSessionPill />
          ) : discoveryDay ? (
            <button
              type="button"
              onClick={endReview}
              title={
                dayIsValid(discoveryDay)
                  ? "回溯至 " + discoveryDay + "，点击返回最新交易日"
                  : "结束回看并返回最新交易日"
              }
              aria-label="结束回看并返回最新交易日"
              className="font-mono-num flex h-7 shrink-0 items-center gap-1 rounded-md bg-gold/10 px-1 text-[11px] text-gold sm:px-2"
            >
              <Undo2 size={13} />
              <span className="hidden sm:inline">回看</span>
              {dayIsValid(discoveryDay) ? discoveryDay.slice(5) : "待核"}
              {dayIdx < 0 && rollingDays.length > 0 && <span className="hidden xl:inline">· 缺指数</span>}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setStreamMode(streamMode === "LIVE" ? "REVIEW" : "LIVE")}
              title="切换行情推送与静默浏览"
              className="hidden h-[30px] shrink-0 items-center gap-2 whitespace-nowrap rounded-md px-1.5 text-xs text-ink2 transition-colors hover:bg-subtle hover:text-ink1 md:flex"
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${streamMode === "LIVE" && wsConnected ? "bg-statusSuccess" : "bg-ink2/60"}`}
              />
              {streamMode === "LIVE" ? sessionLabel : "静默模式"}
            </button>
          )}
          <WindowGroupControl />
          <span className="desk-separator hidden lg:block" />
          <BarrageTopButton />
          <button
            type="button"
            aria-label="消息中心"
            title="消息中心"
            onClick={() =>
              openNotificationDrawer(
                alertCount
                  ? "alerts"
                  : followUnread
                    ? "follows"
                    : unreadAnnouncements
                      ? "announcements"
                      : "alerts"
              )
            }
            className="desk-button relative"
          >
            <Bell size={17} />
            {!hideSymbols && !hideResearch && totalUnreadCount > 0 && (
              <span className="font-mono-num absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-statusDanger px-1 text-[10px] font-bold text-white">
                {totalUnreadCount > 99 ? "99+" : totalUnreadCount}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={togglePrivacy}
            title={privacy ? "显示交易金额" : "隐藏交易金额"}
            aria-label="隐藏交易金额"
            aria-pressed={privacy}
            className={`desk-button ${privacy ? "text-optic" : ""}`}
          >
            {privacy ? <EyeOff size={17} /> : <Eye size={17} />}
          </button>
          <button
            type="button"
            onClick={toggleOpticTheme}
            title="切换深色 / 浅色看盘主题"
            aria-label={opticTheme !== "daylight" ? "切换浅色" : "切换深色"}
            className="desk-button"
          >
            {opticTheme !== "daylight" ? <Sun size={17} /> : <Moon size={17} />}
          </button>
          <div
            ref={menuBoxRef}
            className="relative shrink-0"
            onBlur={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget)) setMenuOpen(false);
            }}
            onKeyDown={(event) => {
              if (event.key === "Escape" && menuOpen) {
                event.stopPropagation();
                setMenuOpen(false);
                menuBoxRef.current?.querySelector("button")?.focus();
              }
            }}
          >
            <button
              type="button"
              onClick={() => setMenuOpen((o) => !o)}
              aria-expanded={menuOpen}
              aria-label="账户与设置"
              className="group flex h-8 items-center gap-1.5 rounded-lg px-0.5 text-xs font-semibold transition-colors hover:bg-subtle aria-expanded:bg-subtle"
            >
              <span className="grid h-7 w-7 place-items-center rounded-full bg-[var(--control-selected)] text-optic">
                {authUser && !hideIdentity ? (
                  (authUser.display_name || authUser.username).slice(0, 1)
                ) : (
                  <UserRound size={16} />
                )}
              </span>
              <span
                className={`hidden max-w-20 truncate ${isHistoricalDate ? "min-[1480px]:inline" : "md:inline"}`}
              >
                {authUser ? (hideIdentity ? "账户" : authUser.display_name || authUser.username) : "登录"}
              </span>
              <ChevronDown
                className={`hidden h-3.5 w-3.5 text-ink2 transition-transform group-aria-expanded:rotate-180 ${isHistoricalDate ? "min-[1480px]:block" : "md:block"}`}
              />
            </button>
            {menuOpen && (
              <div className="glass-surface pgc-pop-in absolute right-0 top-10 z-50 w-56 rounded-xl border border-line-strong p-2 text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    menuBoxRef.current?.querySelector("button")?.focus({ preventScroll: true });
                    setSettingsModalOpen(true);
                  }}
                  className="flex w-full items-center gap-2 rounded-md px-2.5 py-2.5 text-left text-ink1 hover:bg-subtle"
                >
                  <Settings className="h-3.5 w-3.5 text-ink2" />
                  看盘偏好设置
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    menuBoxRef.current?.querySelector("button")?.focus({ preventScroll: true });
                    setShortcutsHelpOpen(true);
                  }}
                  className="mt-1 flex w-full items-center gap-2 rounded-md px-2.5 py-2.5 text-left hover:bg-subtle"
                >
                  <Keyboard size={14} className="text-ink2" />
                  快捷键指南 (?)
                </button>

                <button
                  type="button"
                  onClick={() => {
                    handleToggleSkin();
                    setMenuOpen(false);
                  }}
                  className="mt-1 flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-2.5 text-left text-ink1 hover:bg-subtle"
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

                <button
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    menuBoxRef.current?.querySelector("button")?.focus({ preventScroll: true });
                    if (useTerminalStore.getState().activeView !== "watch") setActiveView("watch");
                    startOnboarding("calibrate");
                  }}
                  className="mt-1 flex w-full items-center gap-2 rounded-md px-2.5 py-2.5 text-left hover:bg-subtle"
                >
                  <Compass size={14} className="text-optic" />
                  重温新手引导
                </button>

                <Link
                  href="/about"
                  title="了解产品"
                  onClick={() => setMenuOpen(false)}
                  className="mt-1 flex w-full items-center gap-2 rounded-md px-2.5 py-2.5 text-left text-ink1 hover:bg-subtle"
                >
                  <BookOpen className="h-3.5 w-3.5 text-optic" />
                  产品介绍
                </Link>

                {authUser ? (
                  <>
                    <Link
                      href="/account"
                      onClick={() => setMenuOpen(false)}
                      className="mt-1 flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-2.5 text-left text-ink1 hover:bg-subtle"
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
                        className="mt-1 flex w-full items-center gap-2 rounded-md px-2.5 py-2.5 text-left font-medium text-gold hover:bg-subtle"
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
                      退出登录{!hideIdentity && " (" + authUser.username + ")"}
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
                      className="flex w-full items-center gap-2 rounded-md px-2.5 py-2.5 text-left font-medium text-optic hover:bg-subtle"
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
                      className="flex w-full items-center gap-2 rounded-md px-2.5 py-2.5 text-left text-ink1 hover:bg-subtle"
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
        <div aria-hidden="true" className="mood-pulse-line pointer-events-none absolute inset-x-0 bottom-0 h-[1.5px]" />
      </header>
      <AnnouncementBanner />
    </>
  );
}
