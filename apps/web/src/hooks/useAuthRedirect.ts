"use client";

import { useCallback } from "react";
import { useRouter } from "next/navigation";
import { buildLoginUrl } from "@/lib/authRedirect";
import { useTerminalStore } from "@/stores/useTerminalStore";

/** Redirect guest users to /login with current market view + stock preserved so login seamlessly returns them. */
export function useAuthRedirect() {
  const router = useRouter();
  const activeView = useTerminalStore((s) => s.activeView);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const pushToast = useTerminalStore((s) => s.pushToast);

  return useCallback(
    (reason?: string, tab: "login" | "register" = "login") => {
      if (reason) {
        pushToast({ title: "请先登录交易账户", description: reason, tone: "warn" });
      }
      router.push(buildLoginUrl({ tab, view: activeView, symbol: activeSymbol, reason }));
    },
    [router, activeView, activeSymbol, pushToast]
  );
}

/** Open the lightweight in-place guest login gate modal (preserves current chart & scroll context). */
export function useGuestAuthGate() {
  const openGuestAuthGate = useTerminalStore((s) => s.openGuestAuthGate);
  return useCallback(
    (reason: string, tab: "login" | "register" = "login") => {
      openGuestAuthGate(reason, tab);
    },
    [openGuestAuthGate]
  );
}
