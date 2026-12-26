"use client";

import { useEffect } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import type { ApiUpdates, ApiReceipt, ApiNotice } from "@pgc-ai/api-contract";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { isReadOnlySession } from "@/lib/authSession";
import { request } from "@/lib/httpClient";
import { publishMemberChange } from "@/lib/memberChanges";

const base = "/user/research-notes/updates";

export function receiptFor(rows: ApiNotice[]): ApiReceipt {
  return {
    observations: rows.map(({ id, count, status, as_of, generation }) => ({
      id,
      count,
      status,
      as_of,
      generation,
    })),
  };
}

function useUpdates(countOnly: boolean) {
  const user = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const visible = useTerminalStore(
    (s) => s.marketMode === "CN_A" && !s.privacyMode && !s.hideResearch && !s.hideSymbols
  );
  const enabled = !isReadOnlySession(user, token) && visible;
  const key = ["user", user, "tracking-updates"];
  const query = useQuery({
    queryKey: [...key, countOnly ? "total" : "latest"],
    queryFn: ({ signal }) =>
      request<ApiUpdates>(base + (countOnly ? "?count_only=true" : ""), { token, signal }),
    enabled,
    refetchInterval: 60_000,
    refetchOnWindowFocus: "always",
    retry: 1,
    staleTime: 10_000,
  });
  return { query, enabled, user, token, key };
}

export function useTrackingCount() {
  const { enabled, query } = useUpdates(true);
  return enabled ? (query.data?.total ?? 0) : 0;
}

export function useTrackingAlerts() {
  const { query, enabled, user, token, key } = useUpdates(false);
  const cache = useQueryClient();
  const total = query.data?.total;
  const received = query.dataUpdatedAt;
  useEffect(() => {
    if (!enabled || total == null || !received) return;
    const countKey = ["user", user, "tracking-updates", "total"];
    if ((cache.getQueryState(countKey)?.dataUpdatedAt ?? 0) <= received) {
      cache.setQueryData<ApiUpdates>(countKey, { total, items: [] }, { updatedAt: received });
    }
  }, [cache, enabled, received, total, user]);
  const mark = useMutation({
    mutationFn: (rows: ApiNotice[]) => {
      if (!enabled || useAuthStore.getState().accessToken !== token) throw Error("请重新登录");
      return request<{ affected: number }>(base + "/read", {
        token,
        method: "POST",
        body: JSON.stringify(receiptFor(rows)),
      });
    },
    retry: false,
    onError: () => {
      if (useAuthStore.getState().accessToken === token)
        useTerminalStore.getState().pushToast({
          title: "研究更新未能标记已读",
          description: "可在消息中心重试。",
          tone: "danger",
        });
    },
    onSuccess: () => publishMemberChange(user, "research"),
    onSettled: () => cache.invalidateQueries({ queryKey: key }),
  });
  return { query, mark, alerts: enabled ? (query.data?.items ?? []) : [] };
}
