"use client";

import { type ReactNode, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { api } from "@/lib/api";
import { silentRefreshAccessToken } from "@/lib/httpClient";
import { hasSessionHint, useAuthStore } from "@/stores/useAuthStore";

/** Resolve the session before mounting the terminal, including quotes and both market feeds. */
export function PrivateWorkspaceGate({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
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
        const config = await api.publicConfig();
        if (!active || useAuthStore.getState().accessToken) return;
        if (config.allow_guest_workspace === true) {
          setAllowGuest(true);
          return;
        }
        setAllowGuest(false);
        const next = window.location.pathname + window.location.search + window.location.hash;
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
  }, [authenticated, pathname, router, attempt]);

  if (authenticated || allowGuest) return <>{children}</>;
  return (
    <main className="grid min-h-dvh place-items-center bg-app px-6 text-ink1">
      <div className="flex flex-col items-center gap-4 text-sm" role="status">
        <PgcBrandBadge size="md" />
        {failure ? (
          <>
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
          </>
        ) : (
          <span className="text-ink2">正在打开工作台…</span>
        )}
      </div>
    </main>
  );
}
