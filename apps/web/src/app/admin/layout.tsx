"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Menu, Moon, Palette, ShieldAlert, ShieldCheck, Sun, X } from "lucide-react";
import { AdminSidebar } from "@/components/admin/AdminSidebar";
import { ToastViewport } from "@/components/layout/ToastViewport";
import { refreshAdminSession } from "@/lib/adminApi";
import { hasSessionHint, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);

  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const toggleColorScheme = useTerminalStore((s) => s.toggleColorScheme);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [authReady, setAuthReady] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const redirectedRef = useRef(false);

  // Sync HTML theme/color scheme attributes so /admin inherits user visual preferences
  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-optic", opticTheme);
    root.setAttribute("data-style", visualStyle);
    root.setAttribute("data-color-scheme", colorScheme);
  }, [opticTheme, visualStyle, colorScheme]);

  // Hydrate in-memory auth session via HttpOnly cookie before enforcing admin RBAC
  useEffect(() => {
    let active = true;
    if (accessToken && authUser) {
      setAuthReady(true);
      return;
    }
    if (!hasSessionHint()) {
      setAuthReady(true);
      return;
    }
    void refreshAdminSession().finally(() => {
      if (active) setAuthReady(true);
    });
    return () => {
      active = false;
    };
  }, [accessToken, authUser]);

  const isAdminAuthorized = Boolean(authReady && accessToken && authUser?.role === "admin");

  // Strict RBAC guard: immediately redirect non-admin or unauthenticated visitors back to "/"
  useEffect(() => {
    if (!authReady) return;
    if (!accessToken || authUser?.role !== "admin") {
      if (!redirectedRef.current) {
        redirectedRef.current = true;
        pushToast({
          title: "无权访问管理后台",
          description: "仅系统管理员账号可进入管理控制台",
          tone: "warn",
        });
      }
      router.replace("/");
    } else {
      redirectedRef.current = false;
    }
  }, [authReady, accessToken, authUser?.role, pushToast, router]);

  if (!authReady || !isAdminAuthorized) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-app px-4 text-ink1">
        <div className="panel-card flex max-w-sm flex-col items-center gap-3 p-6 text-center">
          <span className="flex h-10 w-10 items-center justify-center rounded-full bg-optic/15 text-optic">
            {!authReady ? <ShieldCheck className="h-5 w-5 animate-pulse" /> : <ShieldAlert className="h-5 w-5 text-gold" />}
          </span>
          <div className="text-sm font-bold">
            {!authReady ? "正在验证管理员权限..." : "权限校验未通过，正在返回首页"}
          </div>
          <p className="text-xs text-ink2">
            {!authReady
              ? "请稍候，正在恢复安全会话状态。"
              : "仅系统管理员可访问运营管理控制台。"}
          </p>
          <Link
            href="/"
            className="mt-1 inline-flex items-center gap-1.5 rounded-md border border-hairline bg-subtle px-3 py-1.5 text-xs font-medium text-ink1 hover:border-optic"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            返回看盘终端
          </Link>
        </div>
        <ToastViewport />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen bg-app text-ink1">
      <AdminSidebar
        adminDisplayName={authUser?.display_name}
        adminUsername={authUser?.username}
      />

      {mobileNavOpen && (
        <>
          <div
            onClick={() => setMobileNavOpen(false)}
            className="fixed inset-0 z-30 bg-black/60 backdrop-blur-sm lg:hidden"
          />
          <AdminSidebar
            mobileOpen
            adminDisplayName={authUser?.display_name}
            adminUsername={authUser?.username}
            onNavigate={() => setMobileNavOpen(false)}
          />
        </>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="terminal-topbar sticky top-0 z-20 flex h-12 items-center justify-between gap-3 border-b border-hairline px-4">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setMobileNavOpen((v) => !v)}
              aria-label="切换导航菜单"
              className="rounded-md border border-hairline bg-panel p-1.5 text-ink2 hover:text-ink1 lg:hidden"
            >
              {mobileNavOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            </button>
            <Link
              href="/"
              className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-panel px-2.5 py-1 text-xs font-semibold text-ink1 transition-colors hover:border-optic hover:text-optic"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              返回看盘终端
            </Link>
            <span className="hidden text-[11px] text-ink2 sm:inline">
              独立运营治理后台 · 零行情链路干扰
            </span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleColorScheme}
              title="切换涨跌配色"
              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-panel px-2 py-1 text-[11px] text-ink2 hover:border-optic hover:text-ink1"
            >
              <Palette className="h-3.5 w-3.5 text-optic" />
              <span className="hidden sm:inline">
                {colorScheme === "red-up" ? "红涨绿跌" : "绿涨红跌"}
              </span>
            </button>
            <button
              type="button"
              onClick={toggleOpticTheme}
              title="切换深浅色主题"
              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-panel px-2 py-1 text-[11px] text-ink2 hover:border-optic hover:text-ink1"
            >
              {opticTheme === "midnight" ? (
                <Sun className="h-3.5 w-3.5 text-gold" />
              ) : (
                <Moon className="h-3.5 w-3.5 text-optic" />
              )}
              <span className="hidden sm:inline">
                {opticTheme === "midnight" ? "暗夜模式" : "日间模式"}
              </span>
            </button>
            <span className="font-mono-num hidden items-center gap-1.5 rounded-md border border-gold/40 bg-gold/10 px-2 py-1 text-[11px] font-semibold text-gold md:inline-flex">
              <ShieldCheck className="h-3.5 w-3.5" />
              {authUser?.display_name || authUser?.username} (role: admin)
            </span>
          </div>
        </header>

        <main className="flex-1 overflow-y-auto p-4 md:p-5">{children}</main>
      </div>

      <ToastViewport />
    </div>
  );
}
