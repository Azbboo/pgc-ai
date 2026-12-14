"use client";
import { useCallback, useState, useEffect } from "react";
import type { ApiUsStrategyItem } from "@pgc-ai/api-contract";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { ApiError } from "@/lib/httpClient";
import { usApi } from "@/lib/usApi";
import { legsToStrategyPayload, type EditableLabLeg, type UsStrategyPresetId } from "@/lib/usLabHelpers";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export function useStrategyTemplates(
  underlying: string,
  preset: UsStrategyPresetId,
  legs: EditableLabLeg[],
  setStrategyName: (name: string) => void
) {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const accessToken = useAuthStore((s) => s.accessToken);
  const clearAuth = useAuthStore((s) => s.clearAuth);
  const redirectToLogin = useAuthRedirect();

  const [strategies, setStrategies] = useState<ApiUsStrategyItem[]>([]);
  const [selectedStrategyId, setSelectedStrategyId] = useState("");
  const [templateDialogMode, setTemplateDialogMode] = useState<"save" | "delete" | null>(null);
  const [templateBusy, setTemplateBusy] = useState(false);

  const loadStrategies = useCallback(async () => {
    if (!accessToken) {
      setStrategies([]);
      return;
    }
    try {
      const results = await usApi.listStrategies(accessToken);
      if (useAuthStore.getState().accessToken === accessToken) setStrategies(results);
    } catch {
      if (useAuthStore.getState().accessToken === accessToken) setStrategies([]);
    }
  }, [accessToken]);

  useEffect(() => {
    void loadStrategies();
  }, [loadStrategies]);

  const handleLabMutationError = (err: unknown, title: string, closeTpl = false) => {
    if (accessToken !== useAuthStore.getState().accessToken) return;
    if (err instanceof ApiError && err.status === 401) {
      clearAuth();
      if (closeTpl) setTemplateDialogMode(null);
      redirectToLogin("登录状态已过期，请重新登录");
      return;
    }
    pushToast({
      title,
      description: err instanceof Error ? err.message : undefined,
      tone: "danger",
    });
  };

  const handleSaveTemplate = async (name: string, notes: string) => {
    if (!accessToken) {
      setTemplateDialogMode(null);
      redirectToLogin("登录后可保存并复用个人期权策略模板");
      return;
    }
    if (templateBusy) return;
    setTemplateBusy(true);
    try {
      const created = await usApi.createStrategy(accessToken, legsToStrategyPayload(underlying, name, preset, notes, legs));
      if (accessToken !== useAuthStore.getState().accessToken) return;
      setStrategies((prev) => [created, ...prev]);
      setSelectedStrategyId(created.strategy_id);
      setStrategyName(created.strategy_name);
      setTemplateDialogMode(null);
      pushToast({ title: `已保存策略模板：${created.strategy_name}`, tone: "success" });
    } catch (err) {
      handleLabMutationError(err, "保存策略模板失败", true);
    } finally {
      setTemplateBusy(false);
    }
  };

  const handleDeleteTemplate = async () => {
    if (!accessToken || !selectedStrategyId || templateBusy) return;
    setTemplateBusy(true);
    try {
      await usApi.deleteStrategy(accessToken, selectedStrategyId);
      if (accessToken !== useAuthStore.getState().accessToken) return;
      setStrategies((prev) => prev.filter((s) => s.strategy_id !== selectedStrategyId));
      setSelectedStrategyId("");
      setTemplateDialogMode(null);
      pushToast({ title: "已删除策略模板", tone: "info" });
    } catch (err) {
      handleLabMutationError(err, "删除模板失败", true);
    } finally {
      setTemplateBusy(false);
    }
  };

  const selectedTemplateObj = strategies.find((s) => s.strategy_id === selectedStrategyId);

  return {
    strategies,
    selectedStrategyId,
    setSelectedStrategyId,
    templateDialogMode,
    setTemplateDialogMode,
    templateBusy,
    selectedTemplateObj,
    handleSaveTemplate,
    handleDeleteTemplate,
  };
}
