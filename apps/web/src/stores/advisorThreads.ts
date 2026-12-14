"use client";

import { useCallback } from "react";
import { create } from "zustand";
import { useAuthStore } from "./useAuthStore";
import type { WarRoomChatTurn as Turn } from "@/components/agent/warRoomFormat";

type Thread = { draft: string; turns: Turn[]; sessionId: string | null };
const blank: Thread = { draft: "", turns: [], sessionId: null };
type Memory = { items: Record<string, Thread> };
export const useAdvisorThreads = create<Memory>(() => ({ items: {} }));

useAuthStore.subscribe((s, prev) => {
  if (s.authUser?.user_id !== prev.authUser?.user_id) useAdvisorThreads.setState({ items: {} });
});

export function patchThread(owner: string | undefined, key: string, change: (t: Thread) => Thread) {
  if (!owner || useAuthStore.getState().authUser?.user_id !== owner) return;
  useAdvisorThreads.setState(({ items }) => {
    const next = change(items[key] ?? blank);
    return { items: { ...items, [key]: { ...next, turns: next.turns.slice(-50) } } };
  });
}

export function addQuestion(draft: string, incoming: string) {
  const text = incoming.trim();
  if (!text || draft.trim() === text || draft.trimEnd().endsWith("\n" + text)) return draft;
  return draft.trim() ? draft.trimEnd() + "\n" + text : text;
}

export function useThread(key: string) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const current = useAdvisorThreads((s) => s.items[key] ?? blank);
  const setTurns = useCallback(
    (update: Turn[] | ((old: Turn[]) => Turn[])) => {
      patchThread(owner, key, (t) => ({
        ...t,
        turns: typeof update === "function" ? update(t.turns) : update,
      }));
    },
    [key, owner]
  );
  const setChatInput = useCallback(
    (draft: string) => {
      patchThread(owner, key, (t) => ({ ...t, draft }));
    },
    [owner, key]
  );
  const setSessionId = useCallback(
    (sessionId: string | null) => {
      patchThread(owner, key, (t) => ({ ...t, sessionId }));
    },
    [owner, key]
  );
  return { owner, ...current, setTurns, setChatInput, setSessionId };
}
