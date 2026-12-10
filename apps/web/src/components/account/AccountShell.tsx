"use client";

import { useEffect, useRef, useState } from "react";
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
} from "lucide-react";
import { AnnouncementBanner } from "@/components/layout/AnnouncementBanner";
import { ToastViewport } from "@/components/layout/ToastViewport";
import { SettingsModal } from "@/components/modals/SettingsModal";
import { ShortcutsHelpModal } from "@/components/modals/ShortcutsHelpModal";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import { accountApi } from "@/lib/accountApi";
import { api } from "@/lib/api";
import { performLocalLogout, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { MembershipTab, PLAN_LABELS } from "./MembershipTab";
import { NotificationsTab } from "./NotificationsTab";
import { QuotaUsageTab } from "./QuotaUsageTab";
import { SecurityDevicesTab } from "./SecurityDevicesTab";

export type AccountTabId = "membership" | "quota" | "security" | "notifications";

const ACCOUNT_TABS: Array<{ id: AccountTabId; label: string; Icon: typeof Crown }> = [
  { id: "membership", label: "会员与兑换码", Icon: Crown },
  { id: "quota", label: "额度与用量", Icon: Gauge },
  { id: "security", label: "账号安全与登录设备", Icon: ShieldCheck },
  { id: "notifications", label: "站内通知", Icon: Bell },
];

function parseTab(raw: string | null): AccountTabId {
  if (raw === "quota" || raw === "security" || raw === "notifications" || raw === "membership") {
    return raw;
  }
  return "membership";
}

export function AccountShell() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tabParam = searchParams.get("tab");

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

  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-optic", opticTheme);
    root.setAttribute("data-style", visualStyle);
    root.setAttribute("data-color-scheme", colorScheme);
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

  const membershipQuery = useQuery({
    queryKey: ["account", "membership", uid],
    queryFn: () => accountApi.getMembership(accessToken),
    enabled: Boolean(accessToken),
  });

  const announcementsQuery = useQuery({
    queryKey: ["announcements", "active", "all", uid],
    queryFn: () => accountApi.getActiveAnnouncements(accessToken),
    enabled: Boolean(accessToken),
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
  const mustChangePwd = Boolean(authUser.must_change_password);
  const backTerminalHref = marketMode === "US" ? "/us/options" : "/";

  return (
    <div className="flex min-h-screen flex-col bg-app text-ink1">
      <header className="terminal-topbar sticky top-0 z-30 flex h-12 shrink-0 items-center justify-between gap-2 border-b border-hairline px-4">
        <div className="flex items-center gap-3">
          <Link
            href={backTerminalHref}
            className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-subtle/80 px-2.5 py-1 text-xs font-medium text-ink1 transition-colors hover:border-optic/60"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            返回看盘终端
          </Link>
          <div className="hidden items-center gap-2 sm:flex">
            <PgcBrandBadge size="sm" />
            <span className="text-sm font-bold text-ink1">个人中心</span>
          </div>
        </div>

        <div className="flex items-center gap-2 text-xs">
          <span className="hidden items-center gap-1.5 rounded-md border border-hairline bg-panel px-2.5 py-1 sm:inline-flex">
            <span className="font-semibold text-ink1">{authUser.display_name}</span>
            <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-bold text-optic">
              {planName}
            </span>
          </span>

          <button
            type="button"
            onClick={() => setSettingsModalOpen(true)}
            className="inline-flex h-8 items-center gap-1 rounded-md border border-hairline bg-subtle/80 px-2.5 text-ink1 transition-colors hover:border-optic/60"
          >
            <Settings className="h-3.5 w-3.5 text-ink2" />
            <span className="hidden sm:inline">看盘偏好设置</span>
          </button>

          <button
            type="button"
            onClick={toggleOpticTheme}
            title="切换深色 / 浅色主题"
            className="flex h-8 w-8 items-center justify-center rounded-md border border-hairline bg-subtle/80 text-ink2 transition-colors hover:text-ink1"
          >
            {opticTheme === "midnight" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          </button>

          <button
            type="button"
            disabled={loggingOut}
            onClick={() => void handleLogout()}
            className="inline-flex h-8 items-center gap-1 rounded-md border border-statusDanger/40 bg-statusDanger/10 px-2.5 font-medium text-statusDanger transition-colors hover:bg-statusDanger hover:text-white disabled:opacity-50"
          >
            {loggingOut ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <LogOut className="h-3.5 w-3.5" />
            )}
            <span className="hidden sm:inline">{loggingOut ? "正在退出..." : "退出登录"}</span>
          </button>
        </div>
      </header>

      <AnnouncementBanner />

      <main className="mx-auto w-full max-w-6xl flex-1 space-y-4 px-4 py-6">
        {mustChangePwd && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-statusDanger/50 bg-statusDanger/10 px-4 py-2.5 text-xs">
            <div className="flex items-center gap-2 text-statusDanger">
              <ShieldAlert className="h-4 w-4 shrink-0" />
              <span className="font-semibold">
                当前登录密码为临时密码，请尽快前往「账号安全与登录设备」完成修改。
              </span>
            </div>
            {activeTab !== "security" && (
              <button
                type="button"
                onClick={() => switchTab("security")}
                className="rounded bg-statusDanger px-2.5 py-1 text-[11px] font-bold text-white hover:opacity-90"
              >
                立即改密
              </button>
            )}
          </div>
        )}

        <div className="md:hidden">
          <UnderlineTabs
            ariaLabel="个人中心栏目"
            activeKey={activeTab}
            onChange={switchTab}
            items={ACCOUNT_TABS.map(({ id, label, Icon }) => ({
              key: id,
              label,
              icon: <Icon className="h-3.5 w-3.5" />,
              badge: id === "notifications" && unreadCount > 0 ? unreadCount : null,
            }))}
          />
        </div>

        <div className="flex flex-col gap-5 md:flex-row md:items-start">
          <nav
            role="tablist"
            aria-label="个人中心栏目"
            aria-orientation="vertical"
            className="hidden w-52 shrink-0 flex-col gap-1 border-r border-hairline pr-3 md:flex"
          >
            {ACCOUNT_TABS.map(({ id, label, Icon }) => {
              const active = activeTab === id;
              return (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => switchTab(id)}
                  className={`flex items-center justify-between gap-2 rounded-r-lg border-l-2 px-3 py-2 text-left text-xs transition-colors ${
                    active
                      ? "border-l-optic bg-optic/10 font-semibold text-ink1"
                      : "border-l-transparent text-ink2 hover:bg-subtle/60 hover:text-ink1"
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <Icon className={`h-3.5 w-3.5 shrink-0 ${active ? "text-optic" : ""}`} />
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

          <div role="tabpanel" className="min-w-0 flex-1">
            {activeTab === "membership" && (
              <MembershipTab membership={membershipQuery.data} isLoading={membershipQuery.isLoading} />
            )}
            {activeTab === "quota" && (
              <QuotaUsageTab membership={membershipQuery.data} isLoading={membershipQuery.isLoading} />
            )}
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
