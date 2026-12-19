"use client";

import { create } from "zustand";
import { useAuthStore } from "@/stores/useAuthStore";

type Status = "pending" | "done" | "ignored";
type Turn = Partial<Record<string, Status>>;
const empty: Turn = {};
const useCards = create<{ turns: Map<string, Turn> }>(() => ({ turns: new Map() }));

// This state belongs to the signed-in session, independent of the drawer's lifetime.
useAuthStore.subscribe((next, prev) => {
  if (next.generation !== prev.generation || next.authUser?.user_id !== prev.authUser?.user_id)
    useCards.setState({ turns: new Map() });
});

export function useAdvisorCardState(turnId: string) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const generation = useAuthStore((s) => s.generation);
  const key = JSON.stringify([owner, generation, turnId]);
  const cards = useCards((s) => s.turns.get(key) ?? empty);

  function change(kind: string, status?: Status) {
    const auth = useAuthStore.getState();
    if (!owner || !turnId || auth.generation !== generation || auth.authUser?.user_id !== owner) return false;
    // Read at click time as two mounted views can still have the same stale render.
    const { turns } = useCards.getState();
    const current = turns.get(key) ?? empty;
    if (status === "pending" || status === "ignored") {
      if (current[kind] || Object.values(current).includes("pending")) return false;
    } else if (current[kind] !== "pending") return false;
    const next = new Map(turns);
    next.set(key, { ...current, [kind]: status });
    useCards.setState({ turns: next });
    return true;
  }
  return { owner, cards, busy: Object.values(cards).includes("pending"), change };
}
