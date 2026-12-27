"use client";

import { TerminalBootScreen } from "@/components/shared/WorkspaceBootLoader";
import { type ReactNode, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { useQueryClient } from "@tanstack/react-query";
import { publicConfigQuery } from "@/hooks/usePublicConfig";
import { sanitizeNextUrl } from "@/lib/authRedirect";
import { silentRefreshAccessToken } from "@/lib/httpClient";
import { hasSessionHint, useAuthStore } from "@/stores/useAuthStore";

/** Cover every route, including direct admin visits and mid-session password resets. */
export function PasswordChangeGate({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const required = useAuthStore((s) => Boolean(s.accessToken && s.authUser?.must_change_password));
  const redirect = required && pathname !== "/account";
  useEffect(() => {
    if (redirect) router.replace("/account?tab=security&required=password");
  }, [redirect, router]);
  return redirect ? <TerminalBootScreen label="正在进入账号安全" /> : <>{children}</>;
}

/** Resolve the session before mounting the terminal, including quotes and both market feeds. */
export function PrivateWorkspaceGate({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const client = useQueryClient();
  const authenticated = useAuthStore((s) => Boolean(s.authUser && s.accessToken));
  const [allowGuest, setAllowGuest] = useState(false);
  const [failure, setFailure] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (authenticated) {
      setAllowGuest(false);
      return;
    }
    let active = true;
    const resolve = async () => {
      if (hasSessionHint() && (await silentRefreshAccessToken())) return;
      if (!active) return;
      try {
        const config = await client.fetchQuery(publicConfigQuery);
        if (!active || useAuthStore.getState().accessToken) return;
        if (config.allow_guest_workspace === true) {
          setAllowGuest(true);
          return;
        }
        setAllowGuest(false);
        const next = sanitizeNextUrl(window.location.pathname + window.location.search + window.location.hash);
        router.replace("/login?" + new URLSearchParams({ next }));
      } catch {
        if (active) {
          setAllowGuest(false);
          setFailure(true);
        }
      }
    };
    void resolve();
    return () => {
      active = false;
    };
  }, [authenticated, pathname, router, attempt, client]);

  if (authenticated || allowGuest) return <>{children}</>;
  if (!failure) return <TerminalBootScreen />;
  return (
    <main className="grid min-h-dvh place-items-center bg-app px-6 text-ink1">
      <div className="flex flex-col items-center gap-4 text-sm" role="status">
        <PgcBrandBadge size="md" />
        <p>暂时无法连接工作台，请稍后重试。</p>
        <div className="flex items-center gap-4">
          <button
            className="rounded-lg border border-line-strong px-4 py-2 text-optic hover:bg-subtle"
            onClick={() => {
              setFailure(false);
              setAttempt((n) => n + 1);
            }}
          >
            重新连接
          </button>
          <Link href="/login" className="text-ink2 hover:text-ink1">
            登录
          </Link>
          <Link href="/about" className="text-ink2 hover:text-ink1">
            了解产品
          </Link>
        </div>
      </div>
    </main>
  );
}
