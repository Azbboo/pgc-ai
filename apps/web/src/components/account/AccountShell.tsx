"use client";

import { isLightTheme } from "@/lib/themeRegistry";
import { PrivacyCover } from "@/components/layout/PrivacyControls";

import { syncAppearance } from "@/lib/syncAppearance";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  Bell,
  Crown,
  Gauge,
  Loader2,
  LogOut,
  Moon,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sun,
  UserRound,
} from "lucide-react";
import { AnnouncementBanner } from "@/components/layout/AnnouncementBanner";
import { ToastViewport } from "@/components/layout/ToastViewport";
import { SettingsModal } from "@/components/modals/SettingsModal";
import { ShortcutsHelpModal } from "@/components/modals/ShortcutsHelpModal";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import { usePublicConfig } from "@/hooks/usePublicConfig";
import { accountApi } from "@/lib/accountApi";
import { api } from "@/lib/api";
import { performLocalLogout, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { MembershipTab, PLAN_LABELS } from "./MembershipTab";
import { NotificationsTab } from "./NotificationsTab";
import { QuotaUsageTab } from "./QuotaUsageTab";
import { DataControl } from "./DataControl";
import { SecurityDevicesTab } from "./SecurityDevicesTab";

export type AccountTabId = "membership" | "quota" | "security" | "notifications" | "data";

const ACCOUNT_TABS: Array<{ id: AccountTabId; label: string; Icon: typeof Crown }> = [
  { id: "membership", label: "会员与兑换码", Icon: Crown },
  { id: "quota", label: "额度与用量", Icon: Gauge },
  { id: "security", label: "账号安全与登录设备", Icon: ShieldCheck },
  { id: "data", label: "数据与隐私", Icon: ShieldCheck },
  { id: "notifications", label: "站内通知", Icon: Bell },
];

function parseTab(raw: string | null): AccountTabId {
  if (
    raw === "data" ||
    raw === "quota" ||
    raw === "security" ||
    raw === "notifications" ||
    raw === "membership"
  ) {
    return raw;
  }
  return "membership";
}

export function AccountShell() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tabParam = searchParams.get("tab");

  const hiddenAccount = useTerminalStore((s) => s.hideIdentity);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const settingsModalOpen = useTerminalStore((s) => s.settingsModalOpen);
  const setSettingsModalOpen = useTerminalStore((s) => s.setSettingsModalOpen);
  const shortcutsHelpOpen = useTerminalStore((s) => s.shortcutsHelpOpen);
  const marketMode = useTerminalStore((s) => s.marketMode);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setAuth = useAuthStore((s) => s.setAuth);

  const loggingOutRef = useRef(false);
  const hasHydratedRef = useRef(Boolean(accessToken));
  const [loggingOut, setLoggingOut] = useState(false);
  const [hydrating, setHydrating] = useState(!accessToken);
  const [activeTab, setActiveTab] = useState<AccountTabId>(() => parseTab(tabParam));

  useLayoutEffect(() => {
    syncAppearance(opticTheme, visualStyle, colorScheme);
  }, [opticTheme, visualStyle, colorScheme]);

  useEffect(() => {
    if (tabParam) {
      setActiveTab(parseTab(tabParam));
    }
  }, [tabParam]);

  useEffect(() => {
    if (loggingOutRef.current) {
      return;
    }
    if (accessToken) {
      hasHydratedRef.current = true;
      setHydrating(false);
      return;
    }
    if (hasHydratedRef.current) {
      setHydrating(false);
      router.replace("/login?next=/account");
      return;
    }
    let alive = true;
    setHydrating(true);
    api
      .refreshSession()
      .then((res) => {
        if (!alive || loggingOutRef.current) return;
        if (res.access_token && res.user) {
          hasHydratedRef.current = true;
          setAuth(res.user, res.access_token);
        } else {
          router.replace("/login?next=/account");
        }
      })
      .catch(() => {
        if (alive && !loggingOutRef.current) {
          router.replace("/login?next=/account");
        }
      })
      .finally(() => {
        if (alive) setHydrating(false);
      });
    return () => {
      alive = false;
    };
  }, [accessToken, router, setAuth]);

  const uid = authUser?.user_id ?? "guest";
  const { data: config } = usePublicConfig();
  const mustChangePwd = searchParams.get("required") === "password" || (authUser && Boolean(authUser.must_change_password));

  const membershipQuery = useQuery({
    queryKey: ["account", "membership", uid],
    queryFn: () => accountApi.getMembership(accessToken),
    enabled: Boolean(accessToken) && !mustChangePwd,
  });

  const announcementsQuery = useQuery({
    queryKey: ["announcements", "active", "all", uid],
    queryFn: () => accountApi.getActiveAnnouncements(accessToken),
    enabled: Boolean(accessToken) && !mustChangePwd,
  });

  const switchTab = (tab: AccountTabId) => {
    setActiveTab(tab);
    router.replace(`/account?tab=${tab}`, { scroll: false });
  };

  const handleLogout = async () => {
    if (loggingOutRef.current) return;
    loggingOutRef.current = true;
    setLoggingOut(true);
    try {
      await api.logout().catch(() => {});
    } finally {
      performLocalLogout();
      pushToast({ title: "已退出当前账号", tone: "info" });
      router.replace("/");
    }
  };

  if (hiddenAccount) return <PrivacyCover field="hideIdentity" standalone />;
  if (hydrating || !accessToken || !authUser) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-2 bg-app text-xs text-ink2">
        <Loader2 className="h-5 w-5 animate-spin text-optic" />
        <span>{loggingOut ? "正在退出登录..." : "正在验证登录会话..."}</span>
      </div>
    );
  }

  const planCode = (membershipQuery.data?.plan_code || authUser.plan_code || "free").toLowerCase();
  const planName = membershipQuery.data?.plan_name || PLAN_LABELS[planCode] || "免费版";
  const unreadCount = announcementsQuery.data?.unread_count ?? 0;
  const usAccess = authUser.role === "admin" || config?.us_market_enabled;
  const backTerminalHref = marketMode === "US" && usAccess ? "/us/options" : "/";

  const header = (
    <header className="terminal-topbar sticky top-0 z-30 flex h-11 shrink-0 items-center gap-2 border-b border-hairline px-2 sm:px-4">
      {!mustChangePwd && <Link href={backTerminalHref} className="desk-button" title="返回看盘终端">
        <ArrowLeft size={16} />
        返回看盘
      </Link>}
      {!mustChangePwd && <span className="desk-separator" />}
      <PgcBrandBadge size="sm" className="hidden sm:inline-flex" />
      <h1 className="text-sm font-bold">个人中心</h1>
      <div className="ml-auto flex items-center gap-0.5 sm:gap-2">
        {!mustChangePwd && <button
          type="button"
          title="看盘偏好设置"
          onClick={() => setSettingsModalOpen(true)}
          className="desk-button"
        >
          <Settings size={16} />
          <span className="hidden sm:inline">看盘偏好设置</span>
        </button>}
        <button
          type="button"
          onClick={toggleOpticTheme}
          title="切换深色 / 浅色主题"
          className="desk-button"
        >
          {!isLightTheme(opticTheme) ? <Sun size={16} /> : <Moon size={16} />}
        </button>
        <button
          type="button"
          disabled={loggingOut}
          title="退出登录"
          onClick={() => void handleLogout()}
          className="desk-button"
        >
          {loggingOut ? <Loader2 size={16} className="animate-spin" /> : <LogOut size={16} />}
          <span className="hidden sm:inline">{loggingOut ? "正在退出…" : "退出登录"}</span>
        </button>
      </div>
    </header>
  );

  if (mustChangePwd) {
    return (
      <div className="min-h-screen bg-app text-ink1">
        {header}
        <main className="mx-auto w-full max-w-lg flex-1 space-y-4 px-4 py-8 sm:py-16">
          <h2 className="text-lg font-bold">账号安全与登录设备</h2>
          <div role="alert" className="flex items-start gap-2 rounded-lg border border-gold/45 bg-gold/10 p-3 text-sm leading-6 text-gold">
            <ShieldAlert size={16} className="mt-1 shrink-0" aria-hidden />
            <span>
              {authUser.must_change_password && <strong className="mb-1 block">当前登录密码为临时密码</strong>}
              首次登录或密码已重置，请先修改密码后再进入看盘工作台。
            </span>
          </div>
          <SecurityDevicesTab required />
        </main>
        <ToastViewport />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-app text-ink1">
      {header}
      <AnnouncementBanner />

      <main className="mx-auto w-full max-w-6xl flex-1 space-y-3 px-3 py-4 sm:px-6 md:py-5">
        <div className="flex min-w-0 items-center gap-3 pb-1">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-optic/15 text-optic">
            <UserRound size={22} />
          </div>
          <div className="min-w-0">
            <h2 className="truncate text-lg font-semibold">{authUser.display_name}</h2>
            <p className="truncate text-xs text-ink2">@{authUser.username}</p>
          </div>
          <span className="inline-flex shrink-0 items-center gap-1 rounded-md bg-optic/10 px-2 py-1 text-xs font-semibold text-optic">
            <Crown size={14} />
            {planName}
          </span>
        </div>

        <div className="md:hidden">
          <UnderlineTabs
            ariaLabel="个人中心栏目"
            size="sm"
            activeKey={activeTab}
            onChange={switchTab}
            items={ACCOUNT_TABS.map(({ id, label }) => ({
              key: id,
              label: {
                membership: "会员",
                quota: "用量",
                security: "安全",
                data: "隐私",
                notifications: "通知",
              }[id],
              title: label,
              badge: id === "notifications" && unreadCount > 0 ? unreadCount : null,
            }))}
          />
        </div>

        <div className="flex flex-col gap-5 md:flex-row md:items-start">
          <nav
            role="tablist"
            aria-label="个人中心栏目"
            aria-orientation="vertical"
            onKeyDown={(event) => {
              const step = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
              if (!step) return;
              event.preventDefault();
              const current = ACCOUNT_TABS.findIndex(({ id }) => id === activeTab);
              const next = (current + step + ACCOUNT_TABS.length) % ACCOUNT_TABS.length;
              event.currentTarget.querySelectorAll("button")[next]?.focus();
              switchTab(ACCOUNT_TABS[next].id);
            }}
            className="sticky top-16 hidden w-52 shrink-0 flex-col gap-1.5 md:flex"
          >
            {ACCOUNT_TABS.map(({ id, label, Icon }) => {
              const active = activeTab === id;
              return (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  tabIndex={active ? 0 : -1}
                  onClick={() => switchTab(id)}
                  className={`flex items-center justify-between gap-2 rounded-lg px-3 py-3 text-left text-[13px] transition-colors ${
                    active
                      ? "bg-optic/15 font-semibold text-optic"
                      : "text-ink2 hover:bg-subtle/60 hover:text-ink1"
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <Icon className={`h-4 w-4 shrink-0 ${active ? "text-optic" : ""}`} />
                    <span className="truncate">{label}</span>
                  </span>
                  {id === "notifications" && unreadCount > 0 && (
                    <span className="font-mono-num shrink-0 rounded-full bg-statusDanger px-1.5 py-0.5 text-[10px] font-bold text-white">
                      {unreadCount}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          <div
            role="tabpanel"
            aria-label={ACCOUNT_TABS.find((item) => item.id === activeTab)?.label}
            className="min-w-0 flex-1"
          >
            {activeTab === "membership" && (
              <MembershipTab membership={membershipQuery.data} isLoading={membershipQuery.isLoading} />
            )}
            {activeTab === "quota" && (
              <QuotaUsageTab membership={membershipQuery.data} isLoading={membershipQuery.isLoading} />
            )}
            {activeTab === "data" && <DataControl owner={uid} token={accessToken} />}
            {activeTab === "security" && <SecurityDevicesTab />}
            {activeTab === "notifications" && (
              <NotificationsTab
                membership={membershipQuery.data}
                onGoMembership={() => switchTab("membership")}
              />
            )}
          </div>
        </div>
      </main>

      {settingsModalOpen && <SettingsModal />}
      {shortcutsHelpOpen && <ShortcutsHelpModal />}
      <ToastViewport />
    </div>
  );
}
