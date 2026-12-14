import { api } from "@/lib/api";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { PositionSlot, RiskBookResponse, TradeMirrorEntry } from "@/types/core";

export type BookChange =
  | { kind: "picks"; add?: string[]; remove?: string[] }
  | {
      kind: "notes";
      previous_regime: string;
      previous_theme: string;
      regime: string;
      theme: string;
      add: string[];
      remove: string[];
    }
  | {
      kind: "slot";
      index: number;
      expected_symbol: string;
      expected_locked_at: string | null;
      value: PositionSlot | null;
      basis?: { profile_revision?: number; pool_id?: string; version?: string };
    }
  | { kind: "add_log"; entry: TradeMirrorEntry }
  | { kind: "remove_log"; id: string };

export function slotIdentity(slot: PositionSlot) {
  return { expected_symbol: slot.symbol || "", expected_locked_at: slot.locked_at || null };
}

export function receiveChange(token: string, rb: RiskBookResponse) {
  const state = useAuthStore.getState();
  if (token !== state.accessToken || rb.user_id !== state.authUser?.user_id) return false;
  useTerminalStore.getState().applyRiskBook(rb);
  publishMemberChange(rb.user_id, "book");
  return true;
}

export async function editBook(token: string, change: BookChange) {
  if (!token || useAuthStore.getState().accessToken !== token) return false;
  const result = await api.editRiskBook(token, change);
  return receiveChange(token, result);
}
