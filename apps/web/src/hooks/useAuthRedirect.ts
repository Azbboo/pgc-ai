"use client";

import { useCallback } from "react";
import { useRouter } from "next/navigation";
import { buildLoginUrl } from "@/lib/authRedirect";
import { useTerminalStore } from "@/stores/useTerminalStore";

/** Redirect guest users to /login with current market view + stock preserved so login seamlessly returns them. */
export function useAuthRedirect() {
  const router = useRouter();
  const activeView = useTerminalStore((s) => s.activeView);
  const marketMode = useTerminalStore((s) => s.marketMode);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const usSelectedSymbol = useTerminalStore((s) => s.usSelectedSymbol);
  const pushToast = useTerminalStore((s) => s.pushToast);

  return useCallback(
    (reason?: string, tab: "login" | "register" = "login") => {
      const symbol = marketMode === "US" ? usSelectedSymbol : activeSymbol;
      if (reason) {
        pushToast({ title: "请先登录交易账户", description: reason, tone: "warn" });
      }
      router.push(buildLoginUrl({ tab, view: activeView, symbol, reason }));
    },
    [router, activeView, marketMode, activeSymbol, usSelectedSymbol, pushToast]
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
