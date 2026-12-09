"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import type {
  AgentCatalystItem,
  AgentPickItem,
  AgentProposalItem,
} from "@/types/tradingAgent";
import type { PersonaViewCard, WarRoomChatTurn } from "./warRoomFormat";

interface UseWarRoomAdvisorOptions {
  authenticated: boolean;
  accessToken: string | null;
  focusedSymbol: string;
  onRequireLogin: (reason: string) => void;
  onSyncFocusSymbol: (symbol: string, name?: string) => void;
  onDiscoverPicks: (picks: AgentPickItem[], catalysts: AgentCatalystItem[]) => void;
  onNewProposal: (proposal: AgentProposalItem) => void;
  onErrorToast: (title: string, description?: string) => void;
}

export function useWarRoomAdvisor({
  authenticated,
  accessToken,
  focusedSymbol,
  onRequireLogin,
  onSyncFocusSymbol,
  onDiscoverPicks,
  onNewProposal,
  onErrorToast,
}: UseWarRoomAdvisorOptions) {
  const [advisorOpen, setAdvisorOpen] = useState(false);
  const [deepConsult, setDeepConsult] = useState(true);
  const [chatInput, setChatInput] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [turns, setTurns] = useState<WarRoomChatTurn[]>([]);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const handleSendMessage = useCallback(
    async (overrideText?: string, overrideSymbol?: string) => {
      if (!authenticated) {
        onRequireLogin("登录后即可与交易参谋实时对话、自动核验并一键入池");
        return;
      }
      const text = (overrideText ?? chatInput).trim();
      if (!text || streaming) return;

      const targetSym = (overrideSymbol !== undefined ? overrideSymbol : focusedSymbol).trim();
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;

      const userTurn: WarRoomChatTurn = { id: `u_${Date.now()}`, role: "user", text };
      const advId = `a_${Date.now() + 1}`;
      setTurns((prev) => [
        ...prev,
        userTurn,
        {
          id: advId,
          role: "advisor",
          text: "",
          isStreaming: true,
          statusLabel: "正在连接参谋并校验今日盘面水位...",
          tools: [],
          personas: [],
          picks: [],
          proposals: [],
        },
      ]);
      if (overrideText === undefined) setChatInput("");
      setStreaming(true);

      try {
        await tradingAgentApi.streamAdvisorChat(
          {
            message: text,
            session_id: sessionId,
            symbol: targetSym || undefined,
            deep_consult: deepConsult,
          },
          accessToken,
          (pkt) => {
            if (pkt.event === "status") {
              const lbl = String(pkt.data.label ?? "");
              setTurns((prev) =>
                prev.map((t) => (t.id === advId ? { ...t, statusLabel: lbl } : t))
              );
            } else if (pkt.event === "gate") {
              if (pkt.data.session_id) setSessionId(String(pkt.data.session_id));
              const resolved = String(pkt.data.resolved_symbol ?? "");
              if (resolved && !focusedSymbol) onSyncFocusSymbol(resolved);
            } else if (pkt.event === "tool_result") {
              const tr = {
                tool: String(pkt.data.tool ?? ""),
                label: String(pkt.data.label ?? ""),
                ok: Boolean(pkt.data.ok ?? true),
              };
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId ? { ...t, tools: [...(t.tools ?? []), tr] } : t
                )
              );
            } else if (pkt.event === "persona_view") {
              const pv = pkt.data as unknown as PersonaViewCard;
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId ? { ...t, personas: [...(t.personas ?? []), pv] } : t
                )
              );
            } else if (pkt.event === "picks") {
              const pks = (pkt.data.picks as AgentPickItem[]) ?? [];
              const cats = (pkt.data.catalysts as AgentCatalystItem[]) ?? [];
              if (pks.length > 0 || cats.length > 0) {
                onDiscoverPicks(pks, cats);
              }
              setTurns((prev) =>
                prev.map((t) => (t.id === advId ? { ...t, picks: pks } : t))
              );
            } else if (pkt.event === "delta") {
              const chunk = String(pkt.data.text ?? "");
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId
                    ? { ...t, text: t.text + chunk, statusLabel: "正在实时输出会诊结论..." }
                    : t
                )
              );
            } else if (pkt.event === "proposal") {
              const prop = pkt.data as unknown as AgentProposalItem;
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId
                    ? { ...t, proposals: [...(t.proposals ?? []), prop] }
                    : t
                )
              );
              onNewProposal(prop);
            } else if (pkt.event === "done") {
              const engine = String(pkt.data.engine_mode ?? "");
              const rawCard = pkt.data.verdict_card as Record<string, unknown> | undefined;
              const verdictCard =
                rawCard && typeof rawCard === "object"
                  ? {
                      stance: String(rawCard.stance ?? "观望"),
                      trigger_zone: String(rawCard.trigger_zone ?? ""),
                      invalidation_rule: String(rawCard.invalidation_rule ?? ""),
                      bear_risk: String(rawCard.bear_risk ?? ""),
                    }
                  : undefined;
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId ? { ...t, isStreaming: false, engineMode: engine, verdictCard } : t
                )
              );
            }
          },
          ctrl.signal
        );
      } catch (err) {
        if ((err as Error).name === "AbortError") {
          setTurns((prev) =>
            prev.map((t) =>
              t.id === advId ? { ...t, isStreaming: false, stopped: true } : t
            )
          );
        } else {
          const msg = err instanceof Error ? err.message : "连接参谋失败，请稍后重试";
          setTurns((prev) =>
            prev.map((t) =>
              t.id === advId
                ? { ...t, isStreaming: false, text: t.text || `对话中断：${msg}` }
                : t
            )
          );
          onErrorToast("参谋对话请求失败", msg);
        }
      } finally {
        setTurns((prev) =>
          prev.map((t) => (t.id === advId ? { ...t, isStreaming: false } : t))
        );
        setStreaming(false);
      }
    },
    [
      authenticated,
      onRequireLogin,
      chatInput,
      streaming,
      focusedSymbol,
      sessionId,
      deepConsult,
      accessToken,
      onSyncFocusSymbol,
      onDiscoverPicks,
      onNewProposal,
      onErrorToast,
    ]
  );

  const openWithPrompt = useCallback(
    (prompt: string, sym?: string, name?: string) => {
      if (sym !== undefined) {
        onSyncFocusSymbol(sym, name);
      }
      setAdvisorOpen(true);
      void handleSendMessage(prompt, sym);
    },
    [handleSendMessage, onSyncFocusSymbol]
  );

  const stopStreaming = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const clearTurns = useCallback(() => {
    setTurns([]);
    setSessionId(null);
  }, []);

  return {
    advisorOpen,
    setAdvisorOpen,
    deepConsult,
    setDeepConsult,
    chatInput,
    setChatInput,
    streaming,
    turns,
    handleSendMessage,
    openWithPrompt,
    stopStreaming,
    clearTurns,
  };
}
