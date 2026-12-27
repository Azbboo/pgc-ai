"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import * as Dialog from "@radix-ui/react-dialog";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, ShieldAlert, ShieldCheck } from "lucide-react";
import css from "@/components/admin/admin.module.css";
import { AdminSidebar, SectionLinks } from "@/components/admin/AdminSidebar";
import { PrivacyCover } from "@/components/layout/PrivacyControls";
import { ToastViewport } from "@/components/layout/ToastViewport";
import { useAppearanceSync } from "@/hooks/useAppearanceSync";
import { refreshAdminSession } from "@/lib/adminApi";
import { buildAdminLoginRedirect } from "@/lib/authRedirect";
import { hasSessionHint, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

function AdminUnauthorizedRedirect({
  authReady,
  isAuthenticated,
  isAdmin,
}: {
  authReady: boolean;
  isAuthenticated: boolean;
  isAdmin: boolean;
}) {
  const router = useRouter();
  const pathname = usePathname() || "/admin";
  const searchParams = useSearchParams();
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectedRef = useRef(false);
  const searchStr = searchParams.toString();

  useEffect(() => {
    if (!authReady) return;
    if (!isAuthenticated) {
      redirectedRef.current = true;
      router.replace(buildAdminLoginRedirect(pathname, searchStr));
      return;
    }
    if (!isAdmin) {
      if (!redirectedRef.current) {
        redirectedRef.current = true;
        pushToast({
          title: "无权访问管理后台",
          description: "仅系统管理员账号可进入管理控制台",
          tone: "warn",
        });
      }
      router.replace("/");
      return;
    }
    redirectedRef.current = false;
  }, [authReady, isAuthenticated, isAdmin, pathname, pushToast, router, searchStr]);

  return null;
}

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);

  const hiddenAccount = useTerminalStore((s) => s.hideIdentity);
  useAppearanceSync();

  const [authReady, setAuthReady] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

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
    setAuthReady(false);
    void refreshAdminSession().finally(() => {
      if (active) setAuthReady(true);
    });
    return () => {
      active = false;
    };
  }, [accessToken, authUser]);

  const isAuthenticated = Boolean(accessToken && authUser);
  const isAdminAuthorized = Boolean(authReady && isAuthenticated && authUser?.role === "admin");

  // Enforce RBAC guard unconditionally BEFORE hideIdentity privacy cover so guests / non-admins always redirect
  if (!authReady || !isAdminAuthorized) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-app px-4 text-ink1">
        <Suspense fallback={null}>
          <AdminUnauthorizedRedirect
            authReady={authReady}
            isAuthenticated={isAuthenticated}
            isAdmin={authUser?.role === "admin"}
          />
        </Suspense>
        <div className="panel-card flex max-w-sm flex-col items-center gap-3 p-6 text-center">
          <span className="flex h-10 w-10 items-center justify-center rounded-full bg-optic/15 text-optic">
            {!authReady ? (
              <ShieldCheck className="h-5 w-5 animate-pulse" />
            ) : (
              <ShieldAlert className="h-5 w-5 text-gold" />
            )}
          </span>
          <div className="text-sm font-bold">
            {!authReady
              ? "正在验证管理员权限..."
              : !isAuthenticated
                ? "请先使用管理员账号登录"
                : "权限校验未通过，正在返回首页"}
          </div>
          <p className="text-xs text-ink2">
            {!authReady
              ? "请稍候，正在恢复安全会话状态。"
              : !isAuthenticated
                ? "正在跳转至登录页，登录后将自动返回当前管理页面。"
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

  if (hiddenAccount) return <PrivacyCover field="hideIdentity" standalone />;

  return (
    <div className={css.workspace}>
      <AdminSidebar adminDisplayName={authUser?.display_name} adminUsername={authUser?.username} />

      <Dialog.Root open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/55 backdrop-blur-sm" />
          <Dialog.Content
            aria-describedby={undefined}
            className="fixed inset-y-0 left-0 z-50 w-60 outline-none"
          >
            <Dialog.Title className="sr-only">管理后台导航</Dialog.Title>
            <AdminSidebar
              mobileOpen
              adminDisplayName={authUser?.display_name}
              adminUsername={authUser?.username}
              onNavigate={() => setMobileNavOpen(false)}
            />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      <div className={css.column}>
        <SectionLinks onMenu={() => setMobileNavOpen(true)} />
        <main className={css.content}>{children}</main>
      </div>

      <ToastViewport />
    </div>
  );
}
