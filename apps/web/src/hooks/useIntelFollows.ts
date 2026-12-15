"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import {
  followApi,
  type IntelFollowEventItem,
  type IntelFollowFeedPayload,
  type IntelFollowItem,
  type IntelFollowTargetType,
} from "@/lib/followApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const EMPTY_FEED: IntelFollowFeedPayload = {
  follows: [],
  events: [],
  unread_count: 0,
  unread_by_follow: {},
};

export function normalizeFollowTargetKey(
  targetType: IntelFollowTargetType,
  rawKey: string
): string {
  const clean = String(rawKey || "").trim();
  if (!clean) return "";
  if (targetType !== "STOCK") return clean;
  const upper = clean.toUpperCase();
  if (/^\d{6}\.(SH|SZ|BJ)$/.test(upper)) return upper;
  const digits = upper.replace(/\D/g, "");
  if (digits.length === 6) {
    if (digits.startsWith("6") || digits.startsWith("5")) return `${digits}.SH`;
    if (digits.startsWith("4") || digits.startsWith("8") || digits.startsWith("92")) {
      return `${digits}.BJ`;
    }
    return `${digits}.SZ`;
  }
  return upper;
}

export function followQueryKey(userId?: string | null) {
  return ["intel-follows", "feed", userId || "guest"] as const;
}

export function useIntelFollows(active = true) {
  const domestic = useTerminalStore(s => s.marketMode === "CN_A" && !s.hideSymbols && !s.hideResearch);
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();
  const queryClient = useQueryClient();
  const [mutatingKey, setMutatingKey] = useState<string>("");

  const enabled = Boolean(domestic && active && authUser && accessToken);
  const qKey = followQueryKey(authUser?.user_id);

  const feedQuery = useQuery({
    queryKey: qKey,
    queryFn: () => followApi.getFeed(accessToken!, { days: 7, limit: 80 }),
    enabled,
    staleTime: 30_000,
    refetchInterval: enabled ? 60_000 : false,
  });

  const data = enabled ? feedQuery.data ?? EMPTY_FEED : EMPTY_FEED;

  const findFollow = useCallback(
    (targetType: IntelFollowTargetType, targetKey: string): IntelFollowItem | undefined => {
      const norm = normalizeFollowTargetKey(targetType, targetKey);
      if (!norm) return undefined;
      return data.follows.find(
        (f) =>
          f.target_type === targetType &&
          (f.target_key === norm ||
            f.target_key.toUpperCase() === norm.toUpperCase() ||
            (targetType !== "STOCK" && f.target_name === targetKey.trim()))
      );
    },
    [data.follows]
  );

  const isFollowed = useCallback(
    (targetType: IntelFollowTargetType, targetKey: string): boolean =>
      Boolean(findFollow(targetType, targetKey)),
    [findFollow]
  );

  const invalidate = useCallback(
    () => queryClient.invalidateQueries({ queryKey: ["intel-follows"] }),
    [queryClient]
  );

  const toggleFollow = useCallback(
    async (
      targetType: IntelFollowTargetType,
      targetKey: string,
      targetName?: string
    ): Promise<boolean> => {
      const normKey = normalizeFollowTargetKey(targetType, targetKey);
      if (!normKey) return false;
      if (!authUser || !accessToken) {
        redirectToLogin("登录后可关注个股、游资席位或实盘选手并接收新动态提醒");
        return false;
      }

      const busyId = `${targetType}:${normKey}`;
      setMutatingKey(busyId);
      const displayName = (targetName || targetKey || normKey).trim();
      try {
        const existing = findFollow(targetType, normKey);
        if (existing) {
          await followApi.deleteFollow(accessToken, existing.follow_id);
          await invalidate();
          pushToast({
            title: `已取消关注「${existing.target_name || displayName}」`,
            tone: "info",
          });
          return false;
        }
        await followApi.createFollow(accessToken, {
          target_type: targetType,
          target_key: normKey,
          target_name: displayName,
        });
        await invalidate();
        pushToast({
          title: `已关注「${displayName}」`,
          description: "有新的实盘点评、快讯或龙虎榜上榜时会自动提醒",
          tone: "success",
        });
        return true;
      } catch (err) {
        pushToast({
          title: "更新关注状态失败",
          description: err instanceof Error ? err.message : undefined,
          tone: "danger",
        });
        return Boolean(findFollow(targetType, normKey));
      } finally {
        setMutatingKey("");
      }
    },
    [authUser, accessToken, redirectToLogin, findFollow, invalidate, pushToast]
  );

  const removeFollow = useCallback(
    async (followId: string, label?: string) => {
      if (!accessToken) return;
      await followApi.deleteFollow(accessToken, followId);
      await invalidate();
      pushToast({
        title: `已取消关注${label ? `「${label}」` : ""}`,
        tone: "info",
      });
    },
    [accessToken, invalidate, pushToast]
  );

  const markRead = useCallback(
    async (followId?: string | null) => {
      if (!accessToken) return;
      await followApi.markRead(accessToken, followId);
      await invalidate();
    },
    [accessToken, invalidate]
  );

  return useMemo(
    () => ({
      follows: data.follows,
      events: data.events,
      unreadCount: data.unread_count,
      unreadByFollow: data.unread_by_follow,
      isLoading: feedQuery.isLoading,
      isError: feedQuery.isError,
      isFetching: feedQuery.isFetching,
      mutatingKey,
      findFollow,
      isFollowed,
      toggleFollow,
      removeFollow,
      markRead,
      refetch: feedQuery.refetch,
    }),
    [
      data,
      feedQuery.isLoading,
      feedQuery.isError,
      feedQuery.isFetching,
      feedQuery.refetch,
      mutatingKey,
      findFollow,
      isFollowed,
      toggleFollow,
      removeFollow,
      markRead,
    ]
  );
}

/**
 * Global background alert watcher mounted in TerminalShell.
 * Seeds current unread IDs silently on initial load, and emits Toast alerts
 * whenever subsequent polls discover genuinely new unread events for followed targets.
 */
export function useIntelFollowAlertPoller(enabled = true): void {
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const { events, isLoading, isError } = useIntelFollows(enabled);
  const seenKeysRef = useRef<Set<string> | null>(null);
  const userIdRef = useRef<string>("");

  useEffect(() => {
    const uid = authUser?.user_id || "";
    if (!enabled || !uid || !accessToken) {
      seenKeysRef.current = null;
      userIdRef.current = "";
      return;
    }
    if (userIdRef.current !== uid) {
      seenKeysRef.current = null;
      userIdRef.current = uid;
    }

    if (isLoading || isError) return;
    const unreadEvents: IntelFollowEventItem[] = events.filter((e) => e.is_unread);
    const currentKeys = unreadEvents.map((e) => `${e.follow_id}:${e.event_id}`);

    if (seenKeysRef.current === null) {
      seenKeysRef.current = new Set(currentKeys);
      return;
    }

    const newlyArrived = unreadEvents.filter(
      (e) => !seenKeysRef.current!.has(`${e.follow_id}:${e.event_id}`)
    );
    for (const k of currentKeys) {
      seenKeysRef.current.add(k);
    }

    if (newlyArrived.length > 0) {
      const top = newlyArrived[0];
      pushToast({
        title:
          newlyArrived.length === 1
            ? `关注提醒：${top.target_name} 有新动态`
            : `关注对象新增 ${newlyArrived.length} 条新动态`,
        description: top.title,
        tone: "warn",
      });
    }
  }, [authUser?.user_id, accessToken, events, pushToast, enabled, isLoading, isError]);
}
