"use client";

import Link from "next/link";
import { BookOpen, Sparkles, X } from "lucide-react";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

/** Compact, one-click dismissible 3-step onboarding bar for first-time beta visitors & new accounts. */
export function BetaOnboardingBanner() {
  const onboardingDismissed = useTerminalStore((s) => s.onboardingDismissed);
  const dismissOnboarding = useTerminalStore((s) => s.dismissOnboarding);
  const marketMode = useTerminalStore((s) => s.marketMode);
  const activeView = useTerminalStore((s) => s.activeView);
  const openGuestAuthGate = useTerminalStore((s) => s.openGuestAuthGate);
  const authUser = useAuthStore((s) => s.authUser);

  if (onboardingDismissed || marketMode !== "CN_A" || activeView !== "watch") {
    return null;
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-optic/25 bg-optic/5 px-3 py-1.5 text-[11px] text-ink2">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
        <span className="inline-flex items-center gap-1 font-bold text-optic">
          <Sparkles className="h-3.5 w-3.5" />
          3 步快速上手
        </span>
        <span>
          <b className="text-ink1">①</b> 左侧「主线强势 / 09:25精选」挑标的
        </span>
        <span className="text-ink2/50">→</span>
        <span>
          <b className="text-ink1">②</b> 中栏「盈亏沙盘 / 入池」定低吸与结构止损
        </span>
        <span className="text-ink2/50">→</span>
        <span>
          <b className="text-ink1">③</b> 右栏问参谋双视角验真并设提醒
        </span>
      </div>

      <div className="flex items-center gap-2">
        {!authUser && (
          <button
            type="button"
            onClick={() => openGuestAuthGate("登录后即可云端同步个人自选、研选作战池与盘中盯盘提醒")}
            className="rounded border border-optic/45 bg-optic/15 px-2 py-0.5 font-semibold text-optic transition-colors hover:bg-optic hover:text-slate-950"
          >
            登录同步
          </button>
        )}
        <Link
          href="/about"
          className="hidden items-center gap-1 text-ink2 transition-colors hover:text-optic sm:inline-flex"
        >
          <BookOpen className="h-3 w-3" />
          <span>了解产品</span>
        </Link>
        <button
          type="button"
          onClick={dismissOnboarding}
          aria-label="隐藏上手引导"
          title="隐藏上手引导"
          className="rounded p-0.5 text-ink2 transition-colors hover:bg-subtle hover:text-ink1"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
