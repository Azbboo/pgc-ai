"use client";

import { useQuery } from "@tanstack/react-query";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { researchNotesApi } from "@/lib/researchNotesApi";

export function notebookQueryKey(identity: string | null | undefined) {
  return ["user", identity, "notebook"] as const;
}

export function useNotebook() {
  const identity = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const isChina = useTerminalStore((s) => s.marketMode === "CN_A" && !s.hideResearch && !s.hideSymbols);
  return useQuery({
    queryKey: notebookQueryKey(identity),
    queryFn: ({ signal }) => researchNotesApi.list(token!, signal),
    enabled: Boolean(isChina && token && identity),
    staleTime: 15000,
    refetchInterval: 60000,
    retry: 1,
  });
}
