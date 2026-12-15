"use client";

import type { Ref } from "react";
import { pulseValue } from "@/lib/marketPulse";
import * as Dialog from "@radix-ui/react-dialog";
import {
  Activity,
  BookOpen,
  CandlestickChart,
  CircleHelp,
  ListFilter,
  MessagesSquare,
  X,
} from "lucide-react";
import Link from "next/link";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const STEPS = [
  [ListFilter, "挑股票", "从强势榜或自选里选一只股票，也可以按 / 搜索代码、简称和拼音。"],
  [CandlestickChart, "看走势", "移动十字线查当天的开盘价和收盘价，滚轮缩放。按 F 放大主图，按 Esc 返回。"],
  [MessagesSquare, "做计划", "用盈亏沙盘试算不同价位下的盈亏，再到副驾驶里问个股、设提醒。"],
] as const;

export function BetaOnboardingBanner({ dockRef, index }: { dockRef: Ref<HTMLDivElement>; index: number }) {
  const day = useTerminalStore((s) => s.rollingDays[index]);
  const startOnboarding = useTerminalStore((s) => s.startOnboarding);
  const dismissed = useTerminalStore((s) => s.onboardingDismissed);
  const dismiss = useTerminalStore((s) => s.dismissOnboarding);
  const openGuestAuthGate = useTerminalStore((s) => s.openGuestAuthGate);
  const authUser = useAuthStore((s) => s.authUser);
  const focus = useTerminalStore((s) => s.focusMode);

  return (
    <footer className="hidden h-8 shrink-0 items-center gap-4 bg-rail px-4 text-[11px] text-ink2 lg:flex">
      <span className="flex items-center gap-2 font-medium">
        <Activity size={15} className="text-optic" />
        市场概况
        {day && <time dateTime={day.iso}>{day.iso}</time>}
      </span>
      {day && (
        <>
          <span className="h-3 w-px bg-ink2/30" />
          <span>
            成交额 <b className="font-mono-num ml-1 text-ink1">{day.amt}</b>
          </span>
          <span>
            涨停 <b className="font-mono-num ml-1 text-up">{pulseValue(day, "zt") ?? "—"}</b>
          </span>
          <span>
            跌停 <b className="font-mono-num ml-1 text-down">{pulseValue(day, "dt") ?? "—"}</b>
          </span>
          <span>
            连板 <b className="font-mono-num ml-1 text-ink1">{pulseValue(day, "consecTotal") ?? "—"}</b>
          </span>
          <span>
            最高板 <b className="font-mono-num ml-1 text-gold">{pulseValue(day, "ceil") ?? "—"}</b>
          </span>
        </>
      )}
      <div className="ml-auto" ref={dockRef} />
      <span className="flex items-center gap-1.5">
        <kbd className="pgc-kbd">{focus ? "Esc" : "F"}</kbd>
        {focus ? "退出专注" : "专注看图"}
      </span>
      <Dialog.Root
        onOpenChange={(open) => {
          if (open && !dismissed) dismiss();
        }}
      >
        <Dialog.Trigger className="flex items-center gap-1.5 hover:text-optic">
          <CircleHelp size={14} />
          {dismissed ? "看盘帮助" : "快速上手"}
        </Dialog.Trigger>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm" />
          <Dialog.Content className="glass-surface fixed left-1/2 top-1/2 z-50 max-h-[85dvh] w-[min(92vw,440px)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-md border border-line-strong p-6">
            <Dialog.Close className="desk-button absolute right-4 top-4" aria-label="关闭">
              <X size={17} />
            </Dialog.Close>
            <Dialog.Title className="text-base font-bold">看盘快速上手</Dialog.Title>
            <Dialog.Description className="sr-only">从选股到设置提醒</Dialog.Description>
            {STEPS.map(([Icon, title, description]) => (
              <div key={title} className="mt-5 flex items-start gap-3">
                <Icon size={18} className="shrink-0 text-optic" />
                <div>
                  <h3 className="text-sm font-semibold">{title}</h3>
                  <p className="mt-1 text-[13px] leading-relaxed text-ink2">{description}</p>
                </div>
              </div>
            ))}
            <Dialog.Close
              onClick={() => startOnboarding("calibrate")}
              className="mt-5 w-full rounded-md border border-optic/50 py-2 text-sm font-semibold text-optic hover:bg-optic/10"
            >
              启动互动引导（定轨 + 4 步聚光灯）
            </Dialog.Close>
            <div className="mt-5 flex items-center justify-between border-t border-hairline pt-4 text-xs">
              <Link href="/about" className="flex items-center gap-2 text-ink2 hover:text-optic">
                <BookOpen size={15} />
                了解产品
              </Link>
              {!authUser && (
                <Dialog.Close
                  onClick={() => openGuestAuthGate("登录后可同步自选、待买预案与盯盘提醒")}
                  className="rounded-md bg-optic px-3 py-2 font-semibold text-[var(--control-ink)]"
                >
                  登录同步
                </Dialog.Close>
              )}
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </footer>
  );
}
