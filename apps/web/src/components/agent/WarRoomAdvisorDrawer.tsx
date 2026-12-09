"use client";

import type { ComponentProps } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Sparkles, X } from "lucide-react";
import { WarRoomChatPane } from "./WarRoomChatPane";

interface WarRoomAdvisorDrawerProps extends Omit<ComponentProps<typeof WarRoomChatPane>, "embeddedInDrawer"> {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function WarRoomAdvisorDrawer({
  open,
  onOpenChange,
  ...chatProps
}: WarRoomAdvisorDrawerProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-pop-in fixed bottom-3 right-3 top-3 z-50 flex w-[min(540px,calc(100vw-24px))] flex-col overflow-hidden rounded-2xl border border-line-strong bg-rail shadow-2xl outline-none"
        >
          <div className="flex shrink-0 items-center justify-between border-b border-hairline bg-panel px-4 py-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              <Sparkles className="h-4 w-4 text-optic" />
              交易参谋
            </Dialog.Title>
            <Dialog.Close
              aria-label="关闭参谋抽屉"
              className="rounded-md border border-hairline p-1 text-ink2 transition-colors hover:bg-subtle hover:text-ink1"
            >
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          <WarRoomChatPane {...chatProps} embeddedInDrawer />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
