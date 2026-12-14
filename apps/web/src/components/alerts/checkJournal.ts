import type { QueryClient } from "@tanstack/react-query";
import type { DisciplineCheck } from "@/components/trade/journal";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { signalAlert } from "./channels";

export function afterJournalCheck(cache: QueryClient, owner: string, check?: DisciplineCheck) {
  if (!check || useAuthStore.getState().authUser?.user_id !== owner) return;
  const st = useTerminalStore.getState();
  if (st.privacyMode || st.hideSymbols || st.hideResearch) return;
  if (check.unavailable) {
    st.pushToast({ title: "账本已保存，纪律检查暂不可用", tone: "warn" });
    return;
  }
  if (!check.new?.length) return;
  void cache.invalidateQueries({ queryKey: ["member-inbox", owner, "CN_A"] });
  const messages = check.new.filter((row) => row.interrupt);
  if (messages.length && st.marketMode === "CN_A") {
    signalAlert(messages[0]);
    st.pushToast({
      title: "个人纪律 · " + messages.length + " 项待核对",
      description: messages[0].message,
      tone: "warn",
    });
  }
}
