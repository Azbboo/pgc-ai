"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { publishMemberChange, refreshMemberViews } from "@/hooks/useMemberChanges";
import { api } from "@/lib/api";
import { request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { Plan } from "./journal";
import type { PlanChange, PlanRecord } from "./planModel";

export function usePlans(archived = false, enabled = true, entries = false) {
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  return useQuery({
    queryKey: ["personal-plans", owner, archived, entries],
    queryFn: ({ signal }) =>
      request<Plan[]>("/user/plans?archived=" + archived + (entries ? "&entries=true" : ""), {
        token,
        signal,
      }),
    enabled: !!owner && !!token && !hidden && enabled,
    gcTime: 0,
    staleTime: 15_000,
    retry: false,
  });
}

export function usePlanHistory(id: string | undefined) {
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  return useInfiniteQuery({
    queryKey: ["plan-history", owner, id],
    initialPageParam: 0,
    queryFn: ({ signal, pageParam }) =>
      request<PlanRecord[]>("/user/plans/" + id + "/versions" + (pageParam ? "?before=" + pageParam : ""), {
        token,
        signal,
      }),
    getNextPageParam: (last) => (last.length === 30 ? last.at(-1)?.revision : undefined),
    enabled: !!owner && !!token && !!id,
    retry: false,
    gcTime: 0,
  });
}

export function useCommitPlan(done: () => void) {
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const client = useQueryClient();
  const push = useTerminalStore((s) => s.pushToast);
  return useMutation({
    mutationFn: (event: PlanChange) =>
      request("/user/plans", {
        method: "POST",
        token,
        body: JSON.stringify({ event }),
      }),
    onSuccess: async (_, event) => {
      if (useAuthStore.getState().authUser?.user_id !== owner) return;
      if (!owner) return;
      publishMemberChange(owner, "plans");
      await refreshMemberViews(client, owner, "plans");
      if (useAuthStore.getState().authUser?.user_id !== owner) return;
      if (
        token &&
        event.action !== "check" &&
        event.action !== "connect" &&
        useTerminalStore.getState().monitorRules.some((r) => r.plan_link?.plan_id === event.plan_id)
      ) {
        const latest = await api.getMonitorRules(token).catch(() => null);
        if (useAuthStore.getState().authUser?.user_id !== owner) return;
        if (latest) useTerminalStore.getState().setMonitorRules(latest);
      }
      const messages = {
        connect: "共用入口已更新",
        save: "交易预案已确认",
        check: "已记录本次核验",
        archive: "已归档，可在计划页恢复",
        restore: "已恢复为新版本",
      };
      push({ title: messages[event.action], tone: "success" });
      done();
    },
    retry: false,
  });
}
