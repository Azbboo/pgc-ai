"use client";

import { create } from "zustand";
import { useAuthStore } from "./useAuthStore";

export const useCopilotDrafts = create<{
  bySymbol: Record<string, string>;
  set: (code: string, value: string) => void;
}>((set) => ({
  bySymbol: {},
  set: (code, value) => set(({ bySymbol }) => ({ bySymbol: { ...bySymbol, [code]: value } })),
}));
useAuthStore.subscribe((s, prev) => {
  if (s.authUser?.user_id !== prev.authUser?.user_id) useCopilotDrafts.setState({ bySymbol: {} });
});
