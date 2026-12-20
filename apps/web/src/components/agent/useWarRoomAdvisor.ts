"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useChatModels } from "@/components/advisor/useChatModels";
import { useThread, patchThread, addQuestion } from "@/stores/advisorThreads";
import { useAuthStore } from "@/stores/useAuthStore";
import { ApiError } from "@/lib/httpClient";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import type { AgentCatalystItem, AgentPickItem, AgentProposalItem } from "@/types/tradingAgent";
import { advisorPatch, readable, type AdvisorLens, type AdvisorThoughtState } from "@/components/advisor/advisorTypes";
import type { WarRoomChatTurn } from "./warRoomFormat";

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
  const models = useChatModels();
  const { modelId } = models;
  const [advisorOpen, setAdvisorOpen] = useState(false);
  const [deepConsult, setDeepConsult] = useState(false);
  const [lens, setLens] = useState<AdvisorLens>("balanced");
  const generation = useAuthStore((s) => s.generation);
  const {
    owner,
    draft: chatInput,
    setChatInput,
    sessionId,
    setSessionId,
    turns,
    setTurns,
  } = useThread(focusedSymbol);
  const [streaming, setStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setStreaming(false);
    return () => {
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, [focusedSymbol, owner, generation]);

  const handleSendMessage = useCallback(
    async (overrideText?: string, overrideSymbol?: string, retry?: AdvisorThoughtState) => {
      if (!authenticated) {
        onRequireLogin("登录后即可与交易参谋实时对话、自动核验并一键入池");
        return;
      }
      const text = (overrideText ?? chatInput).trim();
      if (!text || streaming) return;
      if (Array.from(text).length > 800) {
        onErrorToast("问题较长，请分次发送");
        return;
      }

      const targetSym = (overrideSymbol !== undefined ? overrideSymbol : focusedSymbol).trim();
      if (targetSym !== focusedSymbol) {
        patchThread(owner, targetSym, (t) => ({ ...t, draft: addQuestion(t.draft, text) }));
        onSyncFocusSymbol(targetSym);
        return;
      }
      if (abortRef.current) return;
      const ctrl = new AbortController();
      abortRef.current = ctrl;

      const options = {
        question: text,
        lens: retry?.lens ?? lens,
        deepConsult: retry?.deepConsult ?? deepConsult,
      };
      const userTurn: WarRoomChatTurn = { id: `u_${Date.now()}`, role: "user", text };
      const advId = `a_${Date.now() + 1}`;
      setTurns((prev) => [
        ...prev,
        userTurn,
        {
          id: advId,
          symbol: targetSym,
          ...options,
          role: "advisor",
          text: "",
          isStreaming: true,
          statusLabel: "正在核对行情日期和资料来源…",
          tools: [],
          personas: [],
          picks: [],
          proposals: [],
        },
      ]);
      if (overrideText === undefined) setChatInput("");
      setStreaming(true);

      let completed = false;
      let rawText = "";
      try {
        await tradingAgentApi.streamAdvisorChat(
          {
            message: text,
            session_id: retry?.sessionId ?? sessionId,
            symbol: targetSym || undefined,
            deep_consult: options.deepConsult,
            ...(modelId !== "auto" && { model_profile_id: modelId }),
            lens: options.lens,
          },
          accessToken,
          (pkt) => {
            if (
              completed ||
              ctrl.signal.aborted ||
              ctrl !== abortRef.current ||
              generation !== useAuthStore.getState().generation ||
              useAuthStore.getState().authUser?.user_id !== owner
            )
              return;
            if (pkt.event === "reset") {
              rawText = "";
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId ? { ...t, text: "", replaced: true, statusLabel: "正在核对补充资料…" } : t
                )
              );
            } else if (pkt.event === "status") {
              const lbl = String(pkt.data.label ?? "");
              setTurns((prev) => prev.map((t) => (t.id === advId ? { ...t, statusLabel: lbl } : t)));
            } else if (pkt.event === "gate") {
              if (pkt.data.session_id) setSessionId(String(pkt.data.session_id));
              // A result may mention other stocks. Only a user action switches the active conversation.
            } else if (pkt.event === "tool_result") {
              const tr = {
                tool: String(pkt.data.tool ?? ""),
                label: String(pkt.data.label ?? ""),
                ok: Boolean(pkt.data.ok ?? true),
              };
              setTurns((prev) =>
                prev.map((t) => (t.id === advId ? { ...t, tools: [...(t.tools ?? []), tr] } : t))
              );
            } else if (
              [
                "meta",
                "chart_anchors",
                "heartbeat",
                "thought",
                "tool_step",
                "debate_view",
                "action_card",
                "memory_prompt",
                "degraded",
              ].includes(pkt.event)
            ) {
              setTurns((prev) =>
                prev.map((t) => (t.id === advId ? { ...t, ...advisorPatch(t, pkt.event, pkt.data) } : t))
              );
            } else if (pkt.event === "picks") {
              const pks = (pkt.data.picks as AgentPickItem[]) ?? [];
              const cats = (pkt.data.catalysts as AgentCatalystItem[]) ?? [];
              onDiscoverPicks(pks, cats);
              setTurns((prev) => prev.map((t) => (t.id === advId ? { ...t, picks: pks } : t)));
            } else if (pkt.event === "delta") {
              rawText += String(pkt.data.text ?? "");
              const visible = readable(rawText);
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId ? { ...t, text: visible, statusLabel: "正在整理结论…" } : t
                )
              );
            } else if (pkt.event === "proposal") {
              const prop = pkt.data as unknown as AgentProposalItem;
              setTurns((prev) =>
                prev.map((t) => (t.id === advId ? { ...t, proposals: [...(t.proposals ?? []), prop] } : t))
              );
              onNewProposal(prop);
            } else if (pkt.event === "done") {
              const reply = pkt.data.reply;
              if (typeof reply !== "string" || !reply.trim()) return;
              const engine = typeof pkt.data.engine_mode === "string" ? pkt.data.engine_mode : undefined;
              completed = true;
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId
                    ? {
                        ...t,
                        text: readable(reply),
                        isStreaming: false,
                        engineMode: engine,
                        ...advisorPatch(t, "done", pkt.data),
                        replaced: t.replaced || pkt.data.replaced === true,
                      }
                    : t
                )
              );
            }
          },
          ctrl.signal
        );
        if (!completed) throw new Error("Incomplete reply");
      } catch (err) {
        if (completed) return;
        if (ctrl.signal.aborted || (err as Error).name === "AbortError") {
          setTurns((prev) => prev.map((t) => (t.id === advId ? { ...t, isStreaming: false, stopped: true } : t)));
        } else {
          const msg =
            err instanceof ApiError && err.status === 429
              ? "当前额度或请求次数已达上限，请稍后再试。"
              : err instanceof ApiError && err.status === 401
                ? "请重新登录后提问。"
                : "本次回答未收完整，请稍后重试。";
          setTurns((prev) =>
            prev.map((t) =>
              t.id === advId
                ? {
                    ...t,
                    isStreaming: false,
                    interrupted: true,
                    text: "",
                    degraded: {
                      reason_code: "connection",
                      reason_cn: msg,
                      retryable: true,
                      facts_snapshot: {},
                    },
                    actionCards: [],
                    memoryPrompts: [],
                    debateViews: [],
                    thought: "",
                  }
                : t
            )
          );
          onErrorToast("参谋对话请求失败", msg);
        }
      } finally {
        setTurns((prev) => prev.map((t) => (t.id === advId ? { ...t, isStreaming: false } : t)));
        if (abortRef.current === ctrl) {
          abortRef.current = null;
          setStreaming(false);
        }
      }
    },
    [
      authenticated,
      owner,
      setTurns,
      setChatInput,
      setSessionId,
      onRequireLogin,
      chatInput,
      streaming,
      focusedSymbol,
      sessionId,
      deepConsult,
      lens,
      modelId,
      generation,
      accessToken,
      onSyncFocusSymbol,
      onDiscoverPicks,
      onNewProposal,
      onErrorToast,
    ]
  );

  const openWithPrompt = useCallback(
    (prompt: string, sym?: string, name?: string) => {
      if (!authenticated) {
        onRequireLogin("登录后可向副驾驶提问");
        return;
      }
      const key = sym ?? focusedSymbol;
      if (sym !== undefined) onSyncFocusSymbol(sym, name);
      patchThread(owner, key, (t) => ({ ...t, draft: addQuestion(t.draft, prompt) }));
      setAdvisorOpen(true);
    },
    [authenticated, focusedSymbol, onRequireLogin, onSyncFocusSymbol, owner]
  );

  const stopStreaming = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const clearTurns = useCallback(() => {
    abortRef.current?.abort();
    setTurns([]);
    setSessionId(null);
    onDiscoverPicks([], []);
  }, [setTurns, setSessionId, onDiscoverPicks]);

  return {
    models,
    advisorOpen,
    setAdvisorOpen,
    deepConsult,
    setDeepConsult,
    lens,
    setLens,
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
