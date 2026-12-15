"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { publishMemberChange, refreshMemberViews } from "@/hooks/useMemberChanges";
import { tradingAgentApi as agent } from "@/lib/tradingAgentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  AgentPickItem,
  AgentProposalItem,
  ObservationAction,
  ResolveSuggestion,
} from "@/types/tradingAgent";
import { shortCode } from "./warRoomFormat";

const common = { retry: false, staleTime: 30_000 } as const;

function useSuggestionList(status: "PENDING" | "HISTORY", owner: string | undefined, token: string | null) {
  return useInfiniteQuery({
    ...common,
    queryKey: ["advisor", owner, status],
    enabled: !!owner && !!token,
    initialPageParam: 0,
    queryFn: ({ pageParam }) => agent.listProposals(status, token, pageParam),
    getNextPageParam: (page, all) => (page.length < 30 ? undefined : all.length * 30),
    refetchOnWindowFocus: "always",
  });
}

export function useResearchActions(includeRecords = true) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const current = () => !!owner && useAuthStore.getState().authUser?.user_id === owner;
  const login = useGuestAuthGate();
  const client = useQueryClient();
  const toast = useTerminalStore((s) => s.pushToast);
  const [actingKey, setActingKey] = useState("");
  const locks = useRef(new Set<string>());
  const [justChanged, setJustChanged] = useState<Record<string, AgentProposalItem>>({});
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const reader = !hidden && token ? owner : undefined;
  const recordsToken = includeRecords ? token : null;
  const pending = useSuggestionList("PENDING", reader, recordsToken);
  const history = useSuggestionList("HISTORY", reader, recordsToken);
  const ledger = useQuery({
    ...common,
    queryKey: ["advisor", reader, "ledger"],
    enabled: includeRecords && !!reader,
    queryFn: () => agent.getLedger(token, 25),
  });
  const memories = useQuery({
    ...common,
    queryKey: ["advisor", reader, "memories"],
    enabled: includeRecords && !!reader,
    queryFn: () => agent.getMemories(token),
  });
  const loadSideData = useCallback(
    () => client.invalidateQueries({ queryKey: ["advisor", owner] }),
    [client, owner]
  );
  const refresh = () => {
    if (!current() || !owner) return;
    publishMemberChange(owner, "advisor");
    void refreshMemberViews(client, owner, "advisor");
  };

  const byId = useMemo(() => {
    const map: Record<string, AgentProposalItem> = {};
    for (const row of pending.data?.pages.flat() ?? []) map[row.proposal_id] = row;
    Object.assign(map, justChanged);
    for (const row of history.data?.pages.flat() ?? []) {
      if (map[row.proposal_id]?.status !== "REVERSED") map[row.proposal_id] = row;
    }
    return map;
  }, [pending.data, history.data, justChanged]);

  const [now, setNow] = useState(Date.now);
  const proposals = useMemo(
    () =>
      Object.values(byId)
        .filter((p) => p.status === "PENDING" && (!p.expires_at || Date.parse(p.expires_at) > now))
        .sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? "")),
    [byId, now]
  );
  const nextExpiry = Math.min(
    ...proposals.map((p) => Date.parse(p.expires_at ?? "")).filter(Number.isFinite)
  );
  useEffect(() => {
    if (!Number.isFinite(nextExpiry)) return;
    const id = window.setTimeout(
      () => {
        setNow(Date.now());
        void loadSideData();
      },
      Math.min(2_000_000_000, Math.max(0, nextExpiry - Date.now()) + 80)
    );
    return () => window.clearTimeout(id);
  }, [nextExpiry, loadSideData]);

  const handleNewProposal = useCallback(
    (prop: AgentProposalItem) => {
      if (!owner || useAuthStore.getState().authUser?.user_id !== owner || prop.user_id !== owner) return;
      setJustChanged((prev) => ({ ...prev, [prop.proposal_id]: prop }));
      publishMemberChange(owner, "advisor");
      void client.invalidateQueries({ queryKey: ["advisor", owner, "PENDING"] });
    },
    [client, owner]
  );

  const perform = async (symbol: string, action: ObservationAction | "DISMISS", pick?: AgentPickItem) => {
    if (!owner || !token) return login("登录后可保存观察和管理研究候选");
    const key = (pick?.pick_id ?? symbol) + ":" + action;
    if (locks.current.has(key)) return;
    locks.current.add(key);
    setActingKey(key);
    try {
      const name = pick?.name || shortCode(symbol);
      const result = pick
        ? await agent.pickAction(pick.pick_id, { action }, token)
        : action !== "DISMISS"
          ? await agent.observe(symbol, action, token)
          : null;
      if (!current() || !result) return;
      const group = "「" + (result.group_name || "自选") + "」";
      const title =
        action === "DISMISS"
          ? "已忽略 " + name + " 当日候选"
          : action === "ADD_WATCHLIST"
            ? (result.existing ? name + " 已在" : "已将 " + name + " 保留在") + group
            : result.existing
              ? name + " 已在待买预案，保留原计划"
              : "已将 " + name + " 加入待买预案";
      toast({
        title,
        tone: "success",
        description:
          action === "DISMISS"
            ? "可从「建议记录 · 已忽略股票」恢复显示"
            : action === "ADD_RESEARCH_POOL" && !result.existing
              ? "计划比例为零，未启用提醒"
              : undefined,
      });
      refresh();
      return true;
    } catch (e) {
      if (current())
        toast({
          title: "未能保存",
          description: e instanceof Error ? e.message : "请稍后再试",
          tone: "danger",
        });
    } finally {
      locks.current.delete(key);
      setActingKey((old) => (old === key ? "" : old));
    }
  };

  const handleResolveProposal: ResolveSuggestion = async (id, decision, overrides) => {
    if (!owner || !token) return void login("登录后可核对并确认建议");
    if (locks.current.has(id)) throw new Error("正在处理这条建议");
    locks.current.add(id);
    try {
      const updated = await agent.resolveProposal(id, { decision, payload_override: overrides }, token);
      if (!current()) return;
      setJustChanged((prev) => ({ ...prev, [id]: updated }));
      refresh();
      const title =
        decision === "REJECT"
          ? "已忽略建议"
          : decision === "UNDO"
            ? "已撤销本次操作"
            : updated.proposal_type === "BATTLE_PLAN_UPSERT"
              ? "已保存为独立预案"
              : updated.proposal_type === "RISK_BOOK_PLAN"
                ? "已写入五格计划"
                : updated.proposal_type === "MONITOR_RULE_CREATE"
                  ? "提醒已启用"
                  : "已送交策略验证";
      toast({ title, tone: "success" });
    } catch (e) {
      if (current()) {
        void loadSideData();
        throw e;
      }
    } finally {
      locks.current.delete(id);
    }
  };

  const handleUpdateMemory = async (id: string, patch: { is_active?: boolean; weight?: number }) => {
    if (!owner || !token) return login("登录后可调整复盘记忆");
    if (locks.current.has(id)) return;
    locks.current.add(id);
    try {
      const item = await agent.updateMemory(id, patch, token);
      if (!current()) return;
      void memories.refetch();
      publishMemberChange(owner, "advisor");
      toast({
        title:
          patch.is_active === undefined
            ? "复盘权重已更新"
            : item.is_active
              ? "已恢复这条复盘记忆"
              : "已停用这条复盘记忆",
        tone: "success",
      });
    } catch (e) {
      if (current())
        toast({
          title: "更新复盘记忆失败",
          description: e instanceof Error ? e.message : undefined,
          tone: "danger",
        });
    } finally {
      locks.current.delete(id);
    }
  };

  const records = Object.values(byId)
    .filter((p) => p.status !== "PENDING" || (p.expires_at && Date.parse(p.expires_at) <= now))
    .sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""));
  return {
    ledger: ledger.data ?? null,
    memories: memories.data ?? [],
    ledgerError: ledger.isError || memories.isError,
    byId,
    proposals,
    actingKey,
    loadSideData,
    handleResolveProposal,
    handleUpdateMemory,
    handleNewProposal,
    inbox: {
      proposals,
      records,
      pending,
      history,
      onResolve: handleResolveProposal,
      refresh: loadSideData,
    },
    handlePickAction: (pick: AgentPickItem, action: ObservationAction | "DISMISS") =>
      perform(pick.symbol, action, pick),
    handleDirectAddPool: (sym: string) => perform(sym, "ADD_RESEARCH_POOL"),
    handleDirectAddWatchlist: (sym: string) => perform(sym, "ADD_WATCHLIST"),
  };
}

export type AdvisorInboxState = ReturnType<typeof useResearchActions>["inbox"];
