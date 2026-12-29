"use client";

import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { isReadOnlySession } from "@/lib/authSession";
import { persistSopPicks } from "@/lib/sopSync";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { reviewHidden, type RiskGuardState } from "./reviewGuards";

interface ReviewPlanAdderParams {
  tradeDate: string;
  changing: boolean;
  hidden: boolean;
  risk: RiskGuardState;
  sopPicks: string[];
  openGuestAuthGate: (msg: string) => void;
}

/**
 * Day-, mount-, account-, privacy- and risk-bound plan adder for /review.
 * Prevents stale async completions after day switch or unmount from triggering
 * a second write (persistSopPicks) or stale stock toasts.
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
  const seqRef = useRef(0);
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
    return () => {
      mountedRef.current = false;
      seqRef.current += 1;
    };
  }, []);

  useEffect(() => {
    seqRef.current += 1;
  }, [tradeDate, authUser?.user_id]);

  return async (sym: string, name: string) => {
    const clean = sym.toUpperCase();
    const snap = liveRef.current;
    if (snap.hidden || reviewHidden()) return;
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
    const authNow = useAuthStore.getState();
    const token = authNow.accessToken;
    const user = authNow.authUser;
    if (isReadOnlySession(user, token) || !token) {
      openGuestAuthGate("登录后可将复盘标的加入明日计划与待买预案并云端同步");
      return;
    }

    const startDay = snap.tradeDate;
    const startUser = user?.user_id ?? "";
    const seq = ++seqRef.current;

    const isSameSession = () => {
      const auth = useAuthStore.getState();
      return !reviewHidden() && (auth.authUser?.user_id ?? "") === startUser && auth.accessToken === token;
    };
    const isStillValid = () => {
      const cur = liveRef.current;
      return (
        mountedRef.current &&
        seqRef.current === seq &&
        cur.tradeDate === startDay &&
        !cur.changing &&
        !cur.hidden &&
        cur.risk.ready &&
        !cur.risk.hardBlocked.has(clean) &&
        isSameSession()
      );
    };

    try {
      const pool = await api.addResearchPool(token, [clean], "盘后复盘加入");
      if (!isSameSession()) return;
      const confirmed = Array.isArray(pool) && pool.some((x) => x.symbol === clean);
      if (!isStillValid()) {
        if (confirmed) {
          void queryClient.invalidateQueries({ queryKey: ["research-pool"] });
        }
        return;
      }
      if (!confirmed) throw new Error("unconfirmed");
      setResearchPool(pool);
      if (useTerminalStore.getState().sopPicks.includes(clean)) {
        pushToast({ title: `${name} 已在明日计划与待买预案中`, tone: "info" });
        return;
      }
      if (!isStillValid()) return;
      const saved = await persistSopPicks(token, [clean]);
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
    } catch {
      if (!isStillValid()) return;
      pushToast({
        title: "未能确认明日观察，请刷新核对",
        tone: "danger",
      });
    }
  };
}
