"use client";

import type { StudyWatch } from "./studyViewport";
import { create } from "zustand";
import { useAuthStore } from "./useAuthStore";
import type { Brief, Draft, Method, Ref } from "@/components/research/library/client";

export type Scope = {
  symbols: string[];
  question: string;
  focus: string;
  fromDay?: string;
  toDay?: string;
  source?: string;
  period?: string;
  adjustment?: string;
  excerpt?: string;
  locked?: boolean;
  clipped?: boolean;
  challenge?: boolean;
  intent?: "quick" | "standard" | "deep";
  returnTo?: string;
  watch?: StudyWatch;
  follow?: Ref;
};
export type Citation = Pick<Brief, "key" | "revision" | "title" | "symbol" | "kind">;

type Bridge = {
  scope: Scope | null;
  sources: Citation[];
  method: Pick<Method, "key" | "revision" | "title"> | null;
  import?: Draft;
  prepare: (scope: Scope) => void;
  cite: (record: Citation) => void;
  study: (method: Method | null) => void;
  remove: (key: string) => void;
  clear: () => void;
};

const empty = { scope: null, sources: [], method: null, import: undefined };
export const useResearchBridge = create<Bridge>((set) => ({
  ...empty,
  prepare: (scope) => set({ scope, import: undefined }),
  cite: ({ key, revision, title, kind, symbol }) =>
    set((s) => ({
      sources: [...s.sources.filter((r) => r.key !== key), { key, revision, title, kind, symbol }],
    })),
  study: (method) =>
    set({ method: method ? { key: method.key, revision: method.revision, title: method.title } : null }),
  remove: (key) => set((s) => ({ sources: s.sources.filter((r) => r.key !== key) })),
  clear: () => set(empty),
}));
useAuthStore.subscribe((next, prev) => {
  if (next.authUser?.user_id !== prev.authUser?.user_id) useResearchBridge.getState().clear();
});
