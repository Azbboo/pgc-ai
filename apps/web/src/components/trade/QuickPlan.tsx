"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import { PlanDialog } from "./PlanDialog";

export function QuickPlan() {
  const draft = useTerminalStore((s) => s.planDraft);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore(
    (s) => s.privacyMode || s.hideResearch || s.hideSymbols || s.marketMode !== "CN_A"
  );
  if (!draft || draft.owner !== owner || hidden) return null;
  const close = () => useTerminalStore.setState({ planDraft: null });
  return (
    <Dialog.Root
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <PlanDialog key={draft.symbol} symbol={draft.symbol} close={close} />
    </Dialog.Root>
  );
}
