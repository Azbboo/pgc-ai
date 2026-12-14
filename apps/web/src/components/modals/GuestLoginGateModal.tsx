"use client";

import * as Dialog from "@/components/shared/ControlledDialog";
import { useRouter } from "next/navigation";
import { ArrowRight, BellRing, BookmarkCheck, ShieldCheck, UserPlus, X } from "lucide-react";
import { buildLoginUrl } from "@/lib/authRedirect";
import { useTerminalStore } from "@/stores/useTerminalStore";

export function GuestLoginGateModal() {
  const router = useRouter();
  const gate = useTerminalStore((s) => s.guestAuthGate);
  const closeGuestAuthGate = useTerminalStore((s) => s.closeGuestAuthGate);
  const activeView = useTerminalStore((s) => s.activeView);
  const marketMode = useTerminalStore((s) => s.marketMode);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const usSelectedSymbol = useTerminalStore((s) => s.usSelectedSymbol);

  const symbol = marketMode === "US" ? usSelectedSymbol : activeSymbol;

  const goAuth = (tab: "login" | "register") => {
    const reason = gate?.reason;
    closeGuestAuthGate();
    router.push(buildLoginUrl({ tab, view: activeView, symbol, reason }));
  };

  return (
    <Dialog.Root open={Boolean(gate)} onOpenChange={(open) => !open && closeGuestAuthGate()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-[2px]" />
        <Dialog.Content className="glass-surface pgc-pop-in fixed left-1/2 top-1/2 z-50 w-[420px] max-w-[92vw] -translate-x-1/2 -translate-y-1/2 rounded-xl border border-line-strong p-5 text-ink1 shadow-2xl outline-none">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-optic/40 bg-optic/15 text-optic">
                <ShieldCheck className="h-4 w-4" />
              </span>
              <div>
                <Dialog.Title className="text-sm font-bold text-ink1">
                  登录解锁个人同步空间
                </Dialog.Title>
                <p className="text-[11px] text-ink2">当前看盘画面会自动保留，登录后直接回到这里</p>
              </div>
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                aria-label="关闭登录引导"
                className="rounded-md p-1 text-ink2 transition-colors hover:bg-subtle hover:text-ink1"
              >
                <X className="h-4 w-4" />
              </button>
            </Dialog.Close>
          </div>

          {gate?.reason && (
            <div className="mt-3.5 rounded-lg border border-gold/35 bg-gold/10 px-3 py-2 text-xs leading-relaxed text-ink1">
              {gate.reason}
            </div>
          )}

          <div className="mt-3.5 space-y-2 rounded-lg border border-hairline bg-subtle/45 p-3 text-[11.5px] text-ink2">
            <div className="flex items-center gap-2">
              <BookmarkCheck className="h-3.5 w-3.5 shrink-0 text-optic" />
              <span>自选分组、研选作战池与买点止损线云端加密同步</span>
            </div>
            <div className="flex items-center gap-2">
              <BellRing className="h-3.5 w-3.5 shrink-0 text-gold" />
              <span>盘中到价/放量盯盘提醒、游资与选手关注实时推送</span>
            </div>
          </div>

          <div className="mt-4 flex flex-col gap-2 sm:flex-row">
            <button
              type="button"
              onClick={() => goAuth("login")}
              className="inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-[5px] bg-optic px-4 text-xs font-bold text-[var(--control-ink)] transition-all hover:brightness-105"
            >
              <span>立即登录</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => goAuth("register")}
              className="inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-lg border border-line-strong bg-panel px-4 text-xs font-semibold text-ink1 transition-colors hover:border-optic/60 hover:text-optic"
            >
              <UserPlus className="h-3.5 w-3.5 text-gold" />
              <span>注册新账户</span>
            </button>
          </div>

          <button
            type="button"
            onClick={closeGuestAuthGate}
            className="mt-2.5 w-full rounded-md py-1.5 text-center text-[11px] text-ink2 transition-colors hover:text-ink1"
          >
            暂不登录，继续以游客身份看盘
          </button>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
