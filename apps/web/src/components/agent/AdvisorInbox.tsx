"use client";

import { useState } from "react";
import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, RotateCw } from "lucide-react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { publishMemberChange, refreshMemberViews } from "@/hooks/useMemberChanges";
import { tradingAgentApi as agent } from "@/lib/tradingAgentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { WarRoomProposalCard } from "./WarRoomProposalCard";
import type { AdvisorInboxState } from "./useResearchActions";
import { shortCode } from "./warRoomFormat";

function HiddenPicks() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const toast = useTerminalStore((s) => s.pushToast);
  const client = useQueryClient();
  const [busy, setBusy] = useState("");
  const hidden = useInfiniteQuery({
    queryKey: ["advisor", owner, "ignored"],
    retry: false,
    enabled: !!token && !!owner,
    initialPageParam: 0,
    queryFn: ({ pageParam }) => agent.hiddenPicks(token, pageParam),
    getNextPageParam: (items, all) => (items.length === 30 ? all.length * 30 : undefined),
  });
  async function restore(id: string) {
    if (!owner || !token || busy) return;
    setBusy(id);
    try {
      await agent.pickAction(id, { action: "RESTORE" }, token);
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      publishMemberChange(owner, "advisor");
      await refreshMemberViews(client, owner, "advisor");
      if (owner === useAuthStore.getState().authUser?.user_id)
        toast({ title: "已恢复当日候选显示", tone: "success" });
    } catch (e) {
      if (owner === useAuthStore.getState().authUser?.user_id)
        toast({ title: "未能恢复", description: e instanceof Error ? e.message : "请重试", tone: "danger" });
    } finally {
      setBusy("");
    }
  }
  const items = hidden.data?.pages.flat() ?? [];
  return (
    <div className="space-y-2">
      <p className="py-2 leading-5 text-ink2">按入选日期恢复显示。自选和待买预案需要你重新加入。</p>
      {hidden.isLoading ? (
        <p>正在读取…</p>
      ) : hidden.isError ? (
        <button className="desk-button" onClick={() => void hidden.refetch()}>
          重试读取
        </button>
      ) : !items.length ? (
        <p>还没有忽略过股票。</p>
      ) : null}
      {items.map((p) => (
        <div key={p.pick_id} className="flex flex-wrap items-center gap-2 rounded-subtle bg-panel p-3">
          <span>
            {p.name} <span className="font-mono-num text-ink2">{shortCode(p.symbol)}</span>
          </span>
          <time className="font-mono-num text-ink2">{p.trade_date}</time>
          <button
            disabled={!!busy}
            className="desk-button ml-auto !text-optic"
            onClick={() => void restore(p.pick_id)}
          >
            <Eye size={14} />
            {busy === p.pick_id ? "恢复中…" : "恢复显示"}
          </button>
        </div>
      ))}
      {hidden.hasNextPage && (
        <button
          className="desk-button"
          disabled={hidden.isFetchingNextPage}
          onClick={() => void hidden.fetchNextPage()}
        >
          加载更多
        </button>
      )}
    </div>
  );
}

export function AdvisorInbox({ data }: { data: AdvisorInboxState }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const login = useGuestAuthGate();
  const [filter, setFilter] = useState<"待确认" | "处理记录" | "已忽略股票">(
    data.proposals.length || data.pending.isPending ? "待确认" : "处理记录"
  );
  if (!owner)
    return (
      <button className="desk-button" onClick={() => login("登录后查看个人建议记录")}>
        登录后查看建议记录
      </button>
    );
  const list = filter === "待确认" ? data.proposals : data.records;
  const query = filter === "待确认" ? data.pending : data.history;
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-1">
        {(["待确认", "处理记录", "已忽略股票"] as const).map((f) => (
          <button
            key={f}
            type="button"
            aria-pressed={filter === f}
            onClick={() => setFilter(f)}
            className="desk-button !rounded-subtle"
          >
            {f}
          </button>
        ))}
        <button className="desk-button ml-auto" onClick={() => void data.refresh()} aria-label="刷新建议记录">
          <RotateCw size={14} />
        </button>
      </div>
      {filter === "已忽略股票" ? (
        <HiddenPicks />
      ) : (
        <>
          {query.isError && (
            <p role="alert" className="rounded-subtle bg-gold/10 p-3 text-gold">
              记录读取失败
              <button className="desk-button" onClick={() => void data.refresh()}>
                重试
              </button>
            </p>
          )}
          {!list.length && !query.isError && (
            <div className="rounded-subtle bg-panel p-4 leading-6 text-ink2">
              {query.isPending
                ? "正在读取建议…"
                : filter === "待确认"
                  ? "暂无待确认建议。选一只股票，向参谋提出“生成独立预案”或“跌破 10 元提醒我”，核对后再决定是否保存。"
                  : "暂无处理记录。已确认、已忽略、已撤销和过期的建议会保存在这里。"}
            </div>
          )}
          {list.map((p) => (
            <WarRoomProposalCard key={p.proposal_id} proposal={p} onResolve={data.onResolve} />
          ))}
          {query.hasNextPage && (
            <button
              type="button"
              className="desk-button w-full"
              disabled={query.isFetchingNextPage}
              onClick={() => void query.fetchNextPage()}
            >
              {query.isFetchingNextPage ? "正在读取…" : "加载更多"}
            </button>
          )}
        </>
      )}
    </section>
  );
}
