"use client";

import { useRef, useState } from "react";
import { journalQuery } from "@/lib/workspaceQueries";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { acceptJournal } from "./journalCache";
import type { Account, Change, Journal } from "./journal";

type JournalScope = { userId: string; token: string; account: Account; book: string; hidden: boolean };

export function useTradeJournal({ userId, token, account, book, hidden }: JournalScope) {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const submitting = useRef(false);
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const cache = useQueryClient();
  const enabled = !hidden && !!userId && !!token;
  const { data: snapshot, isError, isFetching, isPlaceholderData, refetch } = useQuery({
    ...journalQuery(userId, token, account, book),
    enabled,
    placeholderData: (previous, query) =>
      enabled && query?.queryKey[1] === userId ? keepPreviousData(previous) : undefined,
  });
  // Disabled queries can still return a cache hit. Never expose it under the privacy cover.
  const data = enabled ? snapshot : undefined;
  const save = async (event: Change) => {
    if (!data || submitting.current || isError || isPlaceholderData || hidden) return false;
    if (useAuthStore.getState().authUser?.user_id !== userId) return false;
    submitting.current = true;
    setPending(true);
    setNotice("");
    try {
      const updated = await request<Journal>("/user/trades", {
        token,
        method: "POST",
        body: JSON.stringify({ account, book_id: book, revision: data.revision, event }),
      });
      if (useAuthStore.getState().authUser?.user_id !== userId) return false;
      if (!(await acceptJournal(cache, userId, updated))) return false;
      if (event.kind === "fill") {
        // The chart reads the aggregate account key, while the desk reads an individual book.
        void cache.invalidateQueries({ queryKey: ["trade-journal", userId] }, { cancelRefetch: false });
      }
      pushToast({
        title:
          event.kind === "review" || event.kind === "daily"
            ? "复盘已保存"
            : event.kind === "void"
              ? "已撤销，持仓已重算"
              : account === "actual"
                ? "真实成交已记录"
                : "已记入模拟组合",
        tone: "success",
      });
      return true;
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        if (useAuthStore.getState().authUser?.user_id !== userId) return false;
        if (event.kind === "fill" && event.plan)
          void cache.invalidateQueries({ queryKey: ["personal-plans", userId] });
        const next = (await refetch()).data;
        if (event.kind === "daily" && next?.daily[event.day]?.review_seq !== data.daily[event.day]?.review_seq)
          return false;
        if (
          event.kind === "review" &&
          next?.fills.some(
            (f) => f.seq === event.seq && f.review_seq !== data.fills.find((old) => old.seq === event.seq)?.review_seq
          )
        )
          return false;
        setNotice(
          event.kind === "fill" && event.plan
            ? "计划或账本已有更新，请重新核对关联计划与成交资料。"
            : "账本已有更新，请核对最新流水后再操作。"
        );
      } else {
        setNotice(
          err instanceof ApiError && err.status === 400
            ? err.message
            : err instanceof ApiError && err.status === 422
              ? "请核对日期、证券代码及成交数字。"
              : "未能确认保存结果，请刷新核对后重试。"
        );
      }
      return false;
    } finally {
      submitting.current = false;
      setPending(false);
    }
  };
  return { data, isError, isFetching, isPlaceholderData, refetch, pending, save, notice, setNotice };
}
