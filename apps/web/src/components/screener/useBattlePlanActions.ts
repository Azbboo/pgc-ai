"use client";

import { poolLevels } from "@/lib/researchPoolLevels";
import { useState } from "react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { ApiError } from "@/lib/httpClient";
import { fail } from "./studyModel";
import { api } from "@/lib/api";
import { fmtPrice } from "@/lib/formatters";
import { persistSopPicks } from "@/lib/sopSync";
import { useAuthStore, useTerminalStore, type QuickViewQueueContext } from "@/stores/useTerminalStore";
import type { ResearchPoolItem, StrategyArenaPayload, StrategyArenaSelectionId } from "@/types/terminal";

export function useBattlePlanActions(
  arena: StrategyArenaPayload | null,
  selectionId: StrategyArenaSelectionId,
  setSelectedSyms: (symbols: string[]) => void
) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const replacePool = useTerminalStore((s) => s.setResearchPool);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();
  const [analyzing, setAnalyzing] = useState(false);
  const [reanalyzing, setReanalyzing] = useState(false);
  const [auditingPool, setAuditingPool] = useState(false);

  const current = () => accessToken && useAuthStore.getState().accessToken === accessToken;
  const setResearchPool = (rows: ResearchPoolItem[]) => {
    const owner = useAuthStore.getState().authUser?.user_id;
    if (!owner || !current()) return;
    replacePool(rows);
  };
  const failed = (err: unknown, title: string) => {
    if (!current()) return false;
    pushToast({ title, description: fail(err), tone: "danger" });
    if (err instanceof ApiError && [404, 409].includes(err.status)) {
      void api
        .getResearchPool(accessToken)
        .then((rows) => {
          if (current()) replacePool(rows);
        })
        .catch(() => undefined);
    }
    return false;
  };

  const handleAddToBattlePlan = async (
    symbols: string[],
    customLabel?: string,
    customStrategyId?: string
  ) => {
    if (symbols.length === 0) return;
    if (!accessToken) {
      openGuestAuthGate("登录后可将策略筛选标的加入研选作战池并自动测算低吸与止损位");
      return;
    }
    setAnalyzing(true);
    try {
      const stratName = customLabel || arena?.selected_strategy.name || "选股策略";
      const updated = await api.addResearchPool(accessToken, symbols, stratName, {
        source_strategy: customStrategyId || selectionId,
      });
      if (useAuthStore.getState().accessToken !== accessToken) return;
      setResearchPool(updated);
      const selected = symbols.map((s) => s.toUpperCase()).filter((s) => updated.some((r) => r.symbol === s));
      if (!selected.length || !(await persistSopPicks(accessToken, selected))) {
        pushToast({ title: "观察池已更新，明日观察未能保存，请重试", tone: "warn" });
        return;
      }
      setSelectedSyms([]);
      pushToast({
        title: `已加入明日观察（${selected.length} 只）`,
        description: "已同步至盘后明日计划，点「同步盯盘」可一键挂低吸与止损提醒",
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "加入作战池失败", description: fail(err), tone: "danger" });
    } finally {
      setAnalyzing(false);
    }
  };

  const handleReanalyze = async () => {
    if (!accessToken) {
      openGuestAuthGate("登录后可按最新行情重评作战池标的");
      return;
    }
    setReanalyzing(true);
    try {
      const updated = await api.reanalyzeResearchPool(accessToken);
      if (useAuthStore.getState().accessToken !== accessToken) return;
      setResearchPool(updated);
      pushToast({ title: "已按最新行情重评全部作战标的", tone: "success" });
    } catch (err) {
      pushToast({ title: "重评失败", description: fail(err), tone: "danger" });
    } finally {
      setReanalyzing(false);
    }
  };

  const handleAuditPool = async () => {
    if (!accessToken) {
      openGuestAuthGate("登录后可对个人作战池标的执行次日实盘验真");
      return;
    }
    setAuditingPool(true);
    try {
      const res = await api.auditBattlePlan(accessToken);
      if (useAuthStore.getState().accessToken !== accessToken) return;
      setResearchPool(res.items);
      pushToast({
        title:
          res.audited > 0
            ? `已完成 ${res.audited} 只作战标的次日实盘验真`
            : "当前作战标的待下一个交易日收盘后验真",
        tone: res.audited > 0 ? "success" : "info",
      });
    } catch (err) {
      pushToast({ title: "作战池验真失败", description: fail(err), tone: "danger" });
    } finally {
      setAuditingPool(false);
    }
  };

  const handleUpdatePlannedPct = async (item: ResearchPoolItem, pct: number) => {
    if (!accessToken) {
      openGuestAuthGate("登录后可调整作战池单票计划仓位");
      return;
    }
    try {
      const updated = await api.updateBattlePlanMeta(accessToken, item.symbol, {
        version: item.version,
        planned_pct: pct,
      });
      if (useAuthStore.getState().accessToken !== accessToken) return;
      setResearchPool(updated);
    } catch (err) {
      failed(err, "仓位调整未保存");
    }
  };

  const handleDeletePool = async (item: ResearchPoolItem) => {
    if (!accessToken) {
      openGuestAuthGate("登录后可管理研选作战池标的");
      return false;
    }
    try {
      const updated = await api.deleteResearchPool(accessToken, item.pool_id, item.version);
      if (!current()) return false;
      setResearchPool(updated);
      pushToast({ title: item.name + " 已移出作战池", tone: "info" });
      return true;
    } catch (err) {
      return failed(err, "未能移出作战池");
    }
  };

  const handleTransitionPool = async (
    item: ResearchPoolItem,
    action: "CONFIRM_ENTRY" | "MARK_EXITED" | "ELIMINATE" | "RESET_WATCH",
    entry?: { price: number; alert: boolean }
  ) => {
    if (!accessToken) {
      openGuestAuthGate("登录后可记录研选池入场、持仓防守与淘汰状态");
      return false;
    }
    try {
      const updated = await api.transitionResearchPool(accessToken, item.pool_id, {
        action,
        version: item.version,
        entry_price: entry?.price,
        mount_defense_alert: entry?.alert ?? false,
      });
      if (useAuthStore.getState().accessToken !== accessToken) return false;
      setResearchPool(updated);
      if (entry?.alert) {
        void api
          .getMonitorRules(accessToken)
          .then((rows) => {
            if (current()) setMonitorRules(rows);
          })
          .catch(() => {
            if (current()) pushToast({ title: "防守提醒已保存，提醒列表稍后刷新", tone: "warn" });
          });
      }
      const actionMsg: Record<typeof action, string> = {
        CONFIRM_ENTRY:
          item.name + (entry?.alert ? " 防守和提醒已保存，成交请单独记账" : " 防守已更新，成交请单独记账"),
        MARK_EXITED: `${item.name} 已标记止盈/止损了结`,
        ELIMINATE: `${item.name} 已转入观察淘汰`,
        RESET_WATCH: `${item.name} 已恢复观察等待买点`,
      };
      pushToast({ title: actionMsg[action], tone: action === "CONFIRM_ENTRY" ? "success" : "info" });
      return true;
    } catch (err) {
      return failed(err, entry?.alert ? "防守与提醒均未保存" : "观察状态未更新");
    }
  };

  const handleSyncWatchAndAlerts = async (item: ResearchPoolItem) => {
    if (!accessToken) {
      openGuestAuthGate("登录后可一键推入看盘「今日作战」分组并挂载低吸+止损提醒");
      return;
    }
    const levels = poolLevels(item);
    if (!levels?.canTrack) {
      pushToast({ title: "参考价位待补齐", description: "请先更新研选池行情再设提醒。", tone: "danger" });
      return;
    }
    try {
      const { watchlist, rules, created } = await api.savePricePair(accessToken, {
        symbol: item.symbol,
        name: item.name,
        source: "pool",
        pool_id: item.pool_id,
        version: item.version,
        entry: Number(levels.trig.toFixed(2)),
        stop: Number(levels.stop.toFixed(2)),
      });
      if (useAuthStore.getState().accessToken !== accessToken) return;
      const group = watchlist?.items.find((row) => row.symbol === item.symbol)?.group_name;
      if (watchlist) setWatchlist(watchlist.groups, watchlist.items);
      setMonitorRules(rules);
      pushToast({
        title: `${created ? "已同步看盘与提醒" : "已在盯盘中"} · ${item.name}`,
        description: `${group ? "自选「" + group + "」" : "自选已同步"} · 观察 ≤ ${fmtPrice(levels.trig)} · 止损 ≤ ${fmtPrice(levels.stop)}`,
        tone: "success",
      });
    } catch (err) {
      failed(err, "同步盯盘失败");
    }
  };

  const handleInspectBattleStock = (item: ResearchPoolItem, queue: QuickViewQueueContext) => {
    selectStock(item.symbol, true, queue);
  };

  return {
    analyzing,
    reanalyzing,
    auditingPool,
    handleAddToBattlePlan,
    handleAuditPool,
    handleReanalyze,
    handleInspectBattleStock,
    handleUpdatePlannedPct,
    handleSyncWatchAndAlerts,
    handleTransitionPool,
    handleDeletePool,
  };
}
