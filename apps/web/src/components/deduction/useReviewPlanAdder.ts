"use client";

import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { api } from "@/lib/api";
import { isReadOnlySession } from "@/lib/authSession";
import { persistSopPicks } from "@/lib/sopSync";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { ResearchPoolItem } from "@/types/terminal";
import { reviewHidden, type RiskGuardState } from "./reviewGuards";

interface ReviewPlanAdderParams {
  tradeDate: string;
  changing: boolean;
  hidden: boolean;
  risk: RiskGuardState;
  sopPicks: string[];
  openGuestAuthGate: (msg: string) => void;
}

function mergeResearchPool(existing: ResearchPoolItem[], incoming: ResearchPoolItem[]): ResearchPoolItem[] {
  const bySymbol = new Map<string, ResearchPoolItem>();
  for (const item of existing) {
    if (item?.symbol) bySymbol.set(item.symbol.toUpperCase(), item);
  }
  for (const item of incoming) {
    if (item?.symbol) bySymbol.set(item.symbol.toUpperCase(), item);
  }
  return Array.from(bySymbol.values());
}

/**
 * Day-, mount-, account-, privacy- and risk-bound plan adder for /review.
 * - Separates session/day/account/unmount epoch from per-symbol sequence so consecutive clicks
 *   on distinct stocks both complete without cancelling each other (B5).
 * - Invalidates the real marketQueryKeys.userBundle(owner) when a confirmed first write returns
 *   after day switch or unmount for the same account, without cross-account pollution (B4).
 */
export function useReviewPlanAdder({
  tradeDate,
  changing,
  hidden,
  risk,
  sopPicks,
  openGuestAuthGate,
}: ReviewPlanAdderParams) {
  const queryClient = useQueryClient();
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const mountedRef = useRef(true);
  const sessionEpochRef = useRef(0);
  const symbolSeqMapRef = useRef<Map<string, number>>(new Map());
  const persistChainRef = useRef<Promise<void>>(Promise.resolve());
  const liveRef = useRef({
    tradeDate,
    changing,
    hidden,
    risk,
    sopPicks,
    userId: authUser?.user_id ?? "",
    accessToken,
  });
  liveRef.current = {
    tradeDate,
    changing,
    hidden,
    risk,
    sopPicks,
    userId: authUser?.user_id ?? "",
    accessToken,
  };

  useEffect(() => {
    mountedRef.current = true;
    const seqMap = symbolSeqMapRef.current;
    return () => {
      mountedRef.current = false;
      sessionEpochRef.current += 1;
      seqMap.clear();
    };
  }, []);

  useEffect(() => {
    sessionEpochRef.current += 1;
    symbolSeqMapRef.current.clear();
  }, [tradeDate, authUser?.user_id]);

  useEffect(() => {
    if (hidden) {
      sessionEpochRef.current += 1;
      symbolSeqMapRef.current.clear();
    }
  }, [hidden]);

  useEffect(() => {
    return useTerminalStore.subscribe((state, prev) => {
      if (reviewHidden(state) && !reviewHidden(prev)) {
        sessionEpochRef.current += 1;
        symbolSeqMapRef.current.clear();
      }
    });
  }, []);

  return async (sym: string, name: string) => {
    const clean = sym.toUpperCase();
    const snap = liveRef.current;
    if (snap.hidden || reviewHidden()) return;
    const authNow = useAuthStore.getState();
    const token = authNow.accessToken;
    const user = authNow.authUser;
    if (isReadOnlySession(user, token) || !token) {
      openGuestAuthGate("登录后可将复盘标的加入明日计划与待买预案并云端同步");
      return;
    }
    if (!snap.risk.ready) {
      pushToast({
        title: snap.risk.reason || "当日风险清单暂未就绪，已暂停加入计划",
        tone: "warn",
      });
      return;
    }
    if (snap.risk.hardBlocked.has(clean)) {
      pushToast({
        title: `${name} 触发当日硬风控拦截，禁止加入计划`,
        tone: "warn",
      });
      return;
    }

    const startDay = snap.tradeDate;
    const startUser = user?.user_id ?? "";
    const startGeneration = authNow.generation;
    const startEpoch = sessionEpochRef.current;
    const symSeq = (symbolSeqMapRef.current.get(clean) ?? 0) + 1;
    symbolSeqMapRef.current.set(clean, symSeq);

    const isSameSession = () => {
      const auth = useAuthStore.getState();
      return (
        Boolean(startUser) &&
        Boolean(auth.accessToken) &&
        auth.authUser?.user_id === startUser &&
        auth.generation === startGeneration &&
        !isReadOnlySession(auth.authUser, auth.accessToken)
      );
    };
    const isStillValid = () => {
      const cur = liveRef.current;
      return (
        mountedRef.current &&
        sessionEpochRef.current === startEpoch &&
        symbolSeqMapRef.current.get(clean) === symSeq &&
        cur.tradeDate === startDay &&
        !cur.changing &&
        !cur.hidden &&
        !reviewHidden() &&
        cur.risk.ready &&
        !cur.risk.hardBlocked.has(clean) &&
        isSameSession()
      );
    };

    try {
      const pool = await api.addResearchPool(token, [clean], "盘后复盘加入");
      if (!isSameSession()) return;
      const confirmed = Array.isArray(pool) && pool.some((x) => x.symbol?.toUpperCase() === clean);
      if (!isStillValid()) {
        if (confirmed) {
          void queryClient.invalidateQueries({ queryKey: marketQueryKeys.userBundle(startUser) });
        }
        return;
      }
      if (!confirmed) throw new Error("unconfirmed");
      setResearchPool(mergeResearchPool(useTerminalStore.getState().researchPool, pool));

      const runPersist = async () => {
        if (!isStillValid()) return;
        const liveToken = useAuthStore.getState().accessToken;
        if (!liveToken) return;
        if (useTerminalStore.getState().sopPicks.includes(clean)) {
          pushToast({ title: `${name} 已在明日计划与待买预案中`, tone: "info" });
          return;
        }
        const saved = await persistSopPicks(liveToken, [clean]);
        if (!isStillValid()) return;
        if (!saved) {
          pushToast({ title: "待买预案已更新，明日观察未能保存，请重试", tone: "warn" });
          return;
        }
        pushToast({
          title: `已加入「明日计划」与待买预案：${name}`,
          description: "可在复盘简报的「次日计划」中编辑保存",
          tone: "success",
        });
      };

      const queued = persistChainRef.current.then(runPersist, runPersist);
      persistChainRef.current = queued;
      await queued;
    } catch {
      if (!isStillValid()) return;
      pushToast({
        title: "未能确认明日观察，请刷新核对",
        tone: "danger",
      });
    }
  };
}
