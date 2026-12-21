"use client";

import type { ComponentProps } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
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
          data-advisor-drawer
          aria-describedby={undefined}
          onOpenAutoFocus={event => {
            const field = (event.target as HTMLElement).querySelector("textarea");
            if (!field || !matchMedia("(pointer: fine)").matches) return;
            event.preventDefault();
            field.focus();
            field.setSelectionRange(field.value.length, field.value.length);
          }}
          className="glass-surface pgc-pop-in fixed bottom-3 right-3 top-3 z-50 flex w-[min(540px,calc(100vw-24px))] flex-col overflow-hidden rounded-card bg-rail shadow-2xl outline-none max-sm:inset-0 max-sm:w-full max-sm:rounded-none max-sm:pb-[env(safe-area-inset-bottom)]"
        >
          <div className="flex shrink-0 items-center justify-between bg-panel px-4 pt-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              <Sparkles className="h-4 w-4 text-optic" />
              交易参谋
            </Dialog.Title>
            <Dialog.Close
              aria-label="关闭参谋抽屉"
              className="rounded-subtle bg-subtle p-2 text-ink2 transition-colors hover:bg-subtle hover:text-ink1"
            >
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          <WarRoomChatPane {...chatProps} onCloseDrawer={() => onOpenChange(false)} embeddedInDrawer />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
