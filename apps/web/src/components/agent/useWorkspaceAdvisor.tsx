"use client";

import { useCallback, useState } from "react";
import { isReadOnlySession } from "@/lib/authSession";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useSheetField } from "@/hooks/useSheetField";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { AgentCatalystItem, AgentPickItem } from "@/types/tradingAgent";
import { useResearchActions } from "./useResearchActions";
import { useWarRoomAdvisor } from "./useWarRoomAdvisor";
import { WarRoomAdvisorDrawer } from "./WarRoomAdvisorDrawer";

export function useWorkspaceAdvisor(view: "agent" | "intel", urlSymbol: string) {
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();
  const actions = useResearchActions(view === "agent");
  const [chatPicks, setChatPicks] = useState<AgentPickItem[]>([]);
  const [chatCatalysts, setChatCatalysts] = useState<AgentCatalystItem[]>([]);
  const [focus, setFocus] = useSheetField(view + "/focus/" + urlSymbol, { symbol: urlSymbol, name: "" });
  const { symbol: focusedSymbol, name: focusedName } = focus;
  const syncFocusSymbol = useCallback(
    (symbol: string, name?: string) => {
      setFocus({ symbol, name: name ?? "" });
    },
    [setFocus]
  );

  const handleDiscoverPicks = useCallback((pks: AgentPickItem[], cats: AgentCatalystItem[]) => {
    setChatPicks(pks);
    setChatCatalysts(cats);
  }, []);

  const handleAdvisorError = useCallback(
    (title: string, description?: string) => {
      pushToast({ title, description, tone: "danger" });
    },
    [pushToast]
  );

  const authenticated = !isReadOnlySession(authUser);

  const advisor = useWarRoomAdvisor({
    authenticated,
    accessToken,
    focusedSymbol,
    onRequireLogin: openGuestAuthGate,
    onSyncFocusSymbol: syncFocusSymbol,
    onDiscoverPicks: handleDiscoverPicks,
    onNewProposal: actions.handleNewProposal,
    onErrorToast: handleAdvisorError,
  });

  function renderAdvisor(onSelect: (pick: AgentPickItem) => void, fallbackName = "") {
    return (
      <WarRoomAdvisorDrawer
        open={advisor.advisorOpen}
        onOpenChange={advisor.setAdvisorOpen}
        authenticated={authenticated}
        focusedSymbol={focusedSymbol}
        focusedName={focusedName || fallbackName}
        {...advisor.models}
        lens={advisor.lens}
        onLens={advisor.setLens}
        deepConsult={advisor.deepConsult}
        streaming={advisor.streaming}
        turns={advisor.turns}
        chatInput={advisor.chatInput}
        suggestions={actions.byId}
        onChangeFocusedSymbol={(sym) => syncFocusSymbol(sym)}
        onClearFocusedSymbol={() => syncFocusSymbol("")}
        onToggleDeepConsult={advisor.setDeepConsult}
        onChangeChatInput={advisor.setChatInput}
        onSendMessage={(txt, sym, retry) => void advisor.handleSendMessage(txt, sym, retry)}
        onStopStreaming={advisor.stopStreaming}
        onClearTurns={advisor.clearTurns}
        onRequireLogin={() => openGuestAuthGate("登录后即可与交易参谋实时对话、自动核验并一键入池")}
        onSelectPick={(p) => {
          onSelect(p);
          advisor.setAdvisorOpen(false);
        }}
        onPickAction={(p, act) => void actions.handlePickAction(p, act)}
        onResolveProposal={actions.handleResolveProposal}
        onCopyText={async (txt) => {
          try {
            await navigator.clipboard.writeText(txt);
            pushToast({ title: "已复制参谋结论", tone: "success" });
          } catch {
            pushToast({ title: "复制失败，请手动选中", tone: "warn" });
          }
        }}
      />
    );
  }

  function dismissPick(pick: AgentPickItem) {
    setChatPicks((rows) => rows.filter((x) => x.symbol !== pick.symbol || x.trade_date !== pick.trade_date));
    setFocus((f) => (f.symbol === pick.symbol ? { symbol: "", name: "" } : f));
  }

  return {
    advisor,
    actions,
    renderAdvisor,
    chatPicks,
    chatCatalysts,
    focusedSymbol,
    focusedName,
    syncFocusSymbol,
    dismissPick,
  };
}
