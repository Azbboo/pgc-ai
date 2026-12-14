"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { ArrowRight, Check } from "lucide-react";
import { PgcBrandMark } from "@/components/shared/PgcBrandMark";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

function Preference<T extends string>({ title, value, onChange, choices }: {
  title: string;
  value: T;
  onChange: (value: T) => void;
  choices: [T, string, string?][];
}) {
  return (
    <fieldset className="min-w-0 pt-4">
      <legend className="float-left mb-2 text-xs font-semibold text-ink2">{title}</legend>
      <div className="grid clear-both auto-cols-fr grid-flow-col gap-1.5">
        {choices.map(([id, label, detail]) => (
          <button
            key={id}
            type="button"
            aria-pressed={value === id}
            onClick={() => onChange(id)}
            className="rounded border border-hairline p-2 text-left text-xs hover:border-line-strong aria-pressed:border-optic aria-pressed:bg-optic/5 sm:p-3"
          >
            <span className="flex items-center justify-between gap-1 font-semibold">
              {label}
              {value === id && <Check className="shrink-0 text-optic" size={13} />}
            </span>
            {detail && <span className="mt-1.5 block text-[11px] leading-relaxed text-ink2">{detail}</span>}
          </button>
        ))}
      </div>
    </fieldset>
  );
}

export function WorkbenchCalibrateModal() {
  const userId = useAuthStore((s) => s.authUser?.user_id);
  const navMode = useTerminalStore((s) => s.navMode);
  const setNavMode = useTerminalStore((s) => s.setNavMode);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const setOpticTheme = useTerminalStore((s) => s.setOpticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const setColorScheme = useTerminalStore((s) => s.setColorScheme);
  const closeOnboarding = useTerminalStore((s) => s.closeOnboarding);
  const setOnboardingStage = useTerminalStore((s) => s.setOnboardingStage);

  function enterTour() {
    const desk = useTerminalStore.getState();
    if (desk.activeView !== "watch") desk.setActiveView("watch");
    setOnboardingStage("tour", 0);
  }

  return (
    <Dialog.Root open onOpenChange={(open) => { if (!open) closeOnboarding(userId); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[95] bg-black/50" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[96] max-h-[calc(100dvh-24px)] w-[calc(100vw-24px)] max-w-[540px] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-md border border-line-strong bg-panel p-5 text-ink1 shadow-2xl">
          <header className="flex flex-wrap items-center gap-2">
            <PgcBrandMark size={26} />
            <Dialog.Title className="mr-auto text-base font-bold">欢迎使用 PGC 看盘台</Dialog.Title>
            <span className="font-mono-num rounded border border-hairline px-2 py-1 text-[11px] tabular-nums text-ink2">
              1 / 2 · 工作台定轨
            </span>
          </header>
          <Dialog.Description className="mt-2 border-b border-hairline pb-4 text-xs text-ink2">
            用 10 秒选好看盘习惯。点选立即生效，稍后也能在偏好设置里调整。
          </Dialog.Description>
          <Preference title="导航模式" value={navMode} onChange={setNavMode} choices={[
            ["flight", "时间轨导航（推荐）", "顺着早盘、盘中、复盘切换，看盘区更宽"],
            ["classic", "经典侧栏", "左侧 64px 图标栏，沿用经典终端习惯"],
          ]} />
          <Preference title="光学主题" value={opticTheme} onChange={setOpticTheme} choices={[
            ["midnight", "午夜暗房"], ["oled", "纯黑省电"], ["daylight", "瑞士日光"],
          ]} />
          <Preference title="涨跌配色" value={colorScheme} onChange={setColorScheme} choices={[
            ["red-up", "红涨绿跌（A 股习惯）"], ["green-up", "绿涨红跌（国际习惯）"],
          ]} />
          <footer className="mt-5 flex items-center justify-between gap-2 border-t border-hairline pt-4 text-xs">
            <Dialog.Close className="py-2 text-ink2 hover:text-ink1">跳过引导</Dialog.Close>
            <button
              type="button"
              onClick={enterTour}
              className="inline-flex items-center gap-2 rounded bg-optic px-3 py-2.5 font-semibold text-[var(--control-ink)]"
            >
              进入 4 步实盘导览 <ArrowRight size={14} />
            </button>
          </footer>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
