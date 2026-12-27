"use client";

import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { History, X } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { ResearchShortcuts } from "./WorkspacePreferences";
import { LayoutPresets } from "./LayoutPresets";

export function CompactWatchTools() {
  const [open, setOpen] = useState(false);
  const hideSymbols = useTerminalStore((s) => s.hideSymbols);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger className="desk-button pgc-watch-more" aria-label="更多看盘工具">
        更多
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/40 backdrop-blur-sm" />
        <Dialog.Content className="pgc-pop-in pgc-watch-sheet fixed inset-x-0 bottom-0 z-40 mx-auto max-h-[86dvh] max-w-lg overflow-auto rounded-t-card bg-panel p-4 text-sm text-ink1 shadow-2xl">
          <header className="mb-2 flex items-center justify-between">
            <Dialog.Title className="font-semibold">看盘工具</Dialog.Title>
            <Dialog.Close aria-label="关闭看盘工具" className="desk-button !size-11">
              <X size={17} />
            </Dialog.Close>
          </header>
          <Dialog.Description className="sr-only">开启盲测练盘，或调整看盘布局。</Dialog.Description>
          <div className="grid grid-cols-2 gap-2">
            {!hideSymbols && (
              <Dialog.Close
                className="desk-button"
                onClick={() => useTerminalStore.getState().openDrillModal({ mode: "random" })}
              >
                <History size={15} />
                K 线盲测练盘
              </Dialog.Close>
            )}
            <LayoutPresets onApply={() => setOpen(false)} />
            <ResearchShortcuts onSelect={() => setOpen(false)} />
          </div>
          <p className="mt-3 px-1 text-xs leading-5 text-ink2">
            长按股票可快览。在报价或快览标题上左右滑动切股。
          </p>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
