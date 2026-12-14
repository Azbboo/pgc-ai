"use client";

import { useQuery } from "@tanstack/react-query";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { researchNotesApi } from "@/lib/researchNotesApi";

export function useNotebook() {
  const identity = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const isChina = useTerminalStore((s) => s.marketMode === "CN_A" && !s.hideResearch && !s.hideSymbols);
  return useQuery({
    queryKey: ["user", identity, "notebook"],
    queryFn: ({ signal }) => researchNotesApi.list(token!, signal),
    enabled: Boolean(isChina && token && identity),
    staleTime: 15000,
    refetchInterval: 60000,
    retry: 1,
    gcTime: 0,
  });
}
