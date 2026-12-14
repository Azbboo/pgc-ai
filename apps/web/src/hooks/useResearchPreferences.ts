"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/httpClient";
import { researchNotesApi, type ResearchPreferences } from "@/lib/researchNotesApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { publishMemberChange } from "./useMemberChanges";

export function useResearchPreferences() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.hideResearch || s.hideSymbols);
  const client = useQueryClient(),
    queryKey = ["user", owner, "research-preferences"];
  const data = useQuery({
    queryKey,
    enabled: !!token && !!owner && !hidden,
    gcTime: 0,
    staleTime: 30_000,
    retry: 1,
    queryFn: ({ signal }) => researchNotesApi.preferences(token!, signal),
  });
  const change = useMutation({
    mutationFn: async (patch: Partial<ResearchPreferences>) => {
      if (!data.data || !owner || !token) throw Error();
      await client.cancelQueries({ queryKey });
      return researchNotesApi.savePreferences(token, {
        ...data.data,
        ...patch,
        revision: data.data.revision,
      });
    },
    onSuccess: (p) => {
      if (useAuthStore.getState().authUser?.user_id !== owner) return;
      client.setQueryData(queryKey, p);
      publishMemberChange(owner, "research");
      useTerminalStore.getState().pushToast({ title: "已更新个人研究偏好", tone: "success" });
    },
    onError: (err) => {
      if (useAuthStore.getState().authUser?.user_id !== owner) return;
      void data.refetch();
      useTerminalStore
        .getState()
        .pushToast({
          tone: "warn",
          title:
            err instanceof ApiError && err.status === 409
              ? "另一个窗口已更新，请核对最新设置"
              : "未能更新，请核对研究偏好后重试",
        });
    },
  });
  return { prefs: hidden ? undefined : data.data, change, retry: data.refetch, loading: data.isLoading };
}
