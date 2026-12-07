"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type {
  ApiUsExpirationItem,
  ApiUsLabLegInput,
  ApiUsLabSimulateResponse,
  ApiUsOptionChainResponse,
  ApiUsOptionContractItem,
  ApiUsStrategyItem,
} from "@pgc-ai/api-contract";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { ApiError } from "@/lib/httpClient";
import { usApi } from "@/lib/usApi";
import {
  buildPresetLegs,
  buildSimulateRequest,
  buildUniverseSymbolList,
  clampDteOffset,
  defaultExpirationDate,
  legsToPositionPayload,
  legsToStrategyPayload,
  matchStrategyPreset,
  normalizeLabLegs,
  US_STRATEGY_PRESETS,
  type EditableLabLeg,
  type UsStrategyPresetId,
} from "@/lib/usLabHelpers";
import { createBlankLabLeg, createLabLegFromContract, patchEditableLabLeg } from "@/lib/usLabLegOps";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { UsLabLegBuilder } from "./UsLabLegBuilder";
import { UsLabSaveTemplateDialog } from "./UsLabSaveTemplateDialog";
import { UsLabSlidersAndMetrics } from "./UsLabSlidersAndMetrics";
import { UsLabTopBar } from "./UsLabTopBar";
import { UsPayoffChart } from "./UsPayoffChart";
import { UsPositionLedgerPanel } from "./UsPositionLedgerPanel";

export function UsPayoffLabView() {
  const usSelectedSymbol = useTerminalStore((s) => s.usSelectedSymbol);
  const usUniverse = useTerminalStore((s) => s.usUniverse);
  const setUsUniverse = useTerminalStore((s) => s.setUsUniverse);
  const setUsSelectedSymbol = useTerminalStore((s) => s.setUsSelectedSymbol);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const usLabDraft = useTerminalStore((s) => s.usLabDraft);
  const clearUsLabDraft = useTerminalStore((s) => s.clearUsLabDraft);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const accessToken = useAuthStore((s) => s.accessToken);
  const clearAuth = useAuthStore((s) => s.clearAuth);
  const usDelayMeta = useRealtimeTickStore((s) => s.usDelayMeta);
  const redirectToLogin = useAuthRedirect();

  const initialUl = (usLabDraft?.underlying || usSelectedSymbol || "NVDA").trim().toUpperCase();
  const [underlying, setUnderlying] = useState(initialUl);
  const [preset, setPreset] = useState<UsStrategyPresetId>("SINGLE");
  const [strategyName, setStrategyName] = useState(`${initialUl} 单腿策略推演`);
  const [legs, setLegs] = useState<EditableLabLeg[]>(() =>
    buildPresetLegs("SINGLE", initialUl, 130, defaultExpirationDate())
  );

  const [baseSpot, setBaseSpot] = useState<number>(130);
  const [quoteDelayed, setQuoteDelayed] = useState<boolean>(usDelayMeta.isDelayed);
  const [quoteDelayMins, setQuoteDelayMins] = useState<number>(usDelayMeta.delayMinutes);
  const [expirations, setExpirations] = useState<ApiUsExpirationItem[]>([]);
  const [activeExpiration, setActiveExpiration] = useState<string>(defaultExpirationDate());
  const [chain, setChain] = useState<ApiUsOptionChainResponse | null>(null);

  const [spotShiftPct, setSpotShiftPct] = useState<number>(0);
  const [ivShiftPct, setIvShiftPct] = useState<number>(0);
  const [dteOffset, setDteOffset] = useState<number>(0);

  const [simResult, setSimResult] = useState<ApiUsLabSimulateResponse | null>(null);
  const [simLoading, setSimLoading] = useState(false);

  const [strategies, setStrategies] = useState<ApiUsStrategyItem[]>([]);
  const [selectedStrategyId, setSelectedStrategyId] = useState("");
  const [templateDialogMode, setTemplateDialogMode] = useState<"save" | "delete" | null>(null);
  const [templateBusy, setTemplateBusy] = useState(false);
  const [recordingBusy, setRecordingBusy] = useState(false);
  const [ledgerRefreshSignal, setLedgerRefreshSignal] = useState(0);

  const lastDraftIdRef = useRef<string | null>(null);
  const hasUserEditedLegsRef = useRef<boolean>(false);
  const pendingPresetSyncRef = useRef<string | null>(usLabDraft ? null : initialUl);
  const presetRef = useRef(preset);
  presetRef.current = preset;
  const baseSpotRef = useRef(baseSpot);
  baseSpotRef.current = baseSpot;
  const activeExpirationRef = useRef(activeExpiration);
  activeExpirationRef.current = activeExpiration;

  useEffect(() => {
    if (usUniverse.length > 0) return;
    let alive = true;
    usApi.universe().then((items) => alive && setUsUniverse(items)).catch(() => {});
    return () => { alive = false; };
  }, [usUniverse.length, setUsUniverse]);

  // StrictMode-safe draft hydration + deferred clearUsLabDraft
  useEffect(() => {
    if (!usLabDraft) return;
    if (lastDraftIdRef.current !== usLabDraft.draftId) {
      lastDraftIdRef.current = usLabDraft.draftId;
      hasUserEditedLegsRef.current = true;
      pendingPresetSyncRef.current = null;
      const ul = (usLabDraft.underlying || "NVDA").trim().toUpperCase();
      setUnderlying(ul);
      setUsSelectedSymbol(ul);
      setStrategyName(usLabDraft.strategyName || `${ul} 策略草案`);
      setPreset(matchStrategyPreset(usLabDraft.strategyType));
      setLegs(normalizeLabLegs(usLabDraft.legs, ul, activeExpirationRef.current));
      setSpotShiftPct(0);
      setIvShiftPct(0);
      setDteOffset(0);
    }
    const timer = window.setTimeout(() => clearUsLabDraft(), 0);
    return () => window.clearTimeout(timer);
  }, [usLabDraft, setUsSelectedSymbol, clearUsLabDraft]);

  useEffect(() => {
    let alive = true;
    Promise.all([
      usApi.quote(underlying, "day", 20).catch(() => null),
      usApi.expirations(underlying).catch(() => null),
    ]).then(([qRes, expRes]) => {
      if (!alive) return;
      const resolvedSpot = qRes && Number.isFinite(qRes.price) && qRes.price > 0 ? qRes.price : null;
      if (resolvedSpot !== null) {
        setBaseSpot(resolvedSpot);
        setQuoteDelayed(Boolean(qRes?.is_delayed));
        setQuoteDelayMins(qRes?.delay_minutes ?? 15);
      }
      const exps = expRes?.expirations ?? [];
      setExpirations(exps);
      const curExp = activeExpirationRef.current;
      const resolvedExp =
        exps.length > 0
          ? exps.some((e) => e.expiration === curExp)
            ? curExp
            : exps[0].expiration
          : curExp;
      if (exps.length > 0 && resolvedExp !== curExp) setActiveExpiration(resolvedExp);
      if (
        pendingPresetSyncRef.current === underlying &&
        !hasUserEditedLegsRef.current &&
        !useTerminalStore.getState().usLabDraft
      ) {
        if (resolvedSpot !== null) pendingPresetSyncRef.current = null;
        setLegs(buildPresetLegs(presetRef.current, underlying, resolvedSpot ?? baseSpotRef.current, resolvedExp));
      }
    });
    return () => { alive = false; };
  }, [underlying]);

  useEffect(() => {
    if (!activeExpiration) return;
    let alive = true;
    usApi
      .chain(underlying, activeExpiration)
      .then((res) => {
        if (!alive) return;
        setChain(res);
        if (Number.isFinite(res.spot_price) && res.spot_price > 0) {
          setBaseSpot(res.spot_price);
          if (
            pendingPresetSyncRef.current === underlying &&
            !hasUserEditedLegsRef.current &&
            !useTerminalStore.getState().usLabDraft
          ) {
            pendingPresetSyncRef.current = null;
            setLegs(
              buildPresetLegs(presetRef.current, underlying, res.spot_price, activeExpiration, res.calls ?? [], res.puts ?? [])
            );
          }
        }
      })
      .catch(() => { if (alive) setChain(null); });
    return () => { alive = false; };
  }, [underlying, activeExpiration]);

  const loadStrategies = useCallback(async () => {
    if (!accessToken) {
      setStrategies([]);
      return;
    }
    try {
      setStrategies(await usApi.listStrategies(accessToken));
    } catch {
      setStrategies([]);
    }
  }, [accessToken]);

  useEffect(() => {
    void loadStrategies();
  }, [loadStrategies]);

  const maxDte = useMemo(
    () => Math.max(1, legs.reduce((acc, l) => Math.max(acc, l.dte || 0), 0)),
    [legs]
  );

  useEffect(() => {
    setDteOffset((prev) => clampDteOffset(prev, maxDte));
  }, [maxDte]);

  useEffect(() => {
    if (legs.length === 0) {
      setSimResult(null);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(() => {
      setSimLoading(true);
      const payload = buildSimulateRequest(underlying, baseSpot, spotShiftPct, ivShiftPct, dteOffset, legs);
      usApi
        .simulateLab(payload)
        .then((res) => alive && setSimResult(res))
        .catch(() => {})
        .finally(() => alive && setSimLoading(false));
    }, 110);

    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [underlying, baseSpot, spotShiftPct, ivShiftPct, dteOffset, legs]);

  const universeSymbols = useMemo(() => buildUniverseSymbolList(usUniverse, underlying), [usUniverse, underlying]);

  const chainContracts = useMemo(
    () => ([...(chain?.calls ?? []), ...(chain?.puts ?? [])] as ApiUsOptionContractItem[]).slice(0, 60),
    [chain]
  );

  const handleSelectUnderlying = (nextUl: string) => {
    const clean = nextUl.trim().toUpperCase();
    if (!clean) return;
    clearUsLabDraft();
    hasUserEditedLegsRef.current = false;
    pendingPresetSyncRef.current = clean === underlying ? null : clean;
    setUnderlying(clean);
    setUsSelectedSymbol(clean);
    setPreset("SINGLE");
    setStrategyName(`${clean} 单腿策略推演`);
    setLegs(buildPresetLegs("SINGLE", clean, baseSpot, activeExpiration));
    setSpotShiftPct(0);
    setIvShiftPct(0);
    setDteOffset(0);
  };

  const handleSelectPreset = (nextPreset: UsStrategyPresetId) => {
    clearUsLabDraft();
    setPreset(nextPreset);
    if (nextPreset === "CUSTOM") {
      hasUserEditedLegsRef.current = true;
      pendingPresetSyncRef.current = null;
      return;
    }
    hasUserEditedLegsRef.current = false;
    const label = US_STRATEGY_PRESETS.find((p) => p.id === nextPreset)?.label ?? nextPreset;
    setStrategyName(`${underlying} ${label}`);
    setLegs(buildPresetLegs(nextPreset, underlying, baseSpot, activeExpiration, chain?.calls ?? [], chain?.puts ?? []));
    setDteOffset(0);
  };

  const handleAddLeg = () => {
    hasUserEditedLegsRef.current = true;
    pendingPresetSyncRef.current = null;
    setPreset("CUSTOM");
    setLegs((prev) => [...prev, createBlankLabLeg(underlying, baseSpot, activeExpiration)]);
  };

  const handleAddFromChain = (occ: string) => {
    const found = chainContracts.find((c) => c.occ_symbol === occ);
    if (!found) return;
    hasUserEditedLegsRef.current = true;
    pendingPresetSyncRef.current = null;
    setPreset("CUSTOM");
    setLegs((prev) => [...prev, createLabLegFromContract(found, underlying)]);
  };

  const updateLeg = (id: string, patch: Partial<EditableLabLeg>) => {
    hasUserEditedLegsRef.current = true;
    pendingPresetSyncRef.current = null;
    setPreset("CUSTOM");
    setLegs((prev) => prev.map((leg) => (leg.id === id ? patchEditableLabLeg(leg, patch) : leg)));
  };

  const handleLoadTemplate = (strategyId: string) => {
    setSelectedStrategyId(strategyId);
    const tpl = strategies.find((s) => s.strategy_id === strategyId);
    if (!tpl) return;
    clearUsLabDraft();
    hasUserEditedLegsRef.current = true;
    pendingPresetSyncRef.current = null;
    setUnderlying(tpl.underlying);
    setStrategyName(tpl.strategy_name);
    setLegs(normalizeLabLegs((tpl.legs ?? []) as ApiUsLabLegInput[], tpl.underlying, activeExpiration));
  };

  const handleLabMutationError = (err: unknown, title: string, closeTpl = false) => {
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
    setTemplateBusy(true);
    try {
      const created = await usApi.createStrategy(
        accessToken,
        legsToStrategyPayload(underlying, name, preset, notes, legs)
      );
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
    if (!accessToken || !selectedStrategyId) return;
    setTemplateBusy(true);
    try {
      await usApi.deleteStrategy(accessToken, selectedStrategyId);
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

  const handleRecordToLedger = async () => {
    if (!accessToken) {
      redirectToLogin("登录后可将推演策略一键记入模拟账本");
      return;
    }
    if (legs.length === 0) {
      pushToast({ title: "请至少保留一条有效合约腿", tone: "warn" });
      return;
    }
    setRecordingBusy(true);
    try {
      const groupId = `lab-${Date.now().toString(36)}`;
      await usApi.createPosition(
        accessToken,
        legsToPositionPayload(underlying, groupId, strategyName, legs)
      );
      setLedgerRefreshSignal((n) => n + 1);
      pushToast({
        title: `已记入模拟账本（${legs.length} 条合约腿）`,
        description: "组合浮动盈亏与汇总风控指标已同步更新",
        tone: "success",
      });
    } catch (err) {
      handleLabMutationError(err, "记入模拟账本失败");
    } finally {
      setRecordingBusy(false);
    }
  };

  const selectedTemplateObj = strategies.find((s) => s.strategy_id === selectedStrategyId);

  return (
    <div className="flex min-h-[calc(100vh-44px)] w-full flex-col gap-2 bg-app p-2.5 text-xs lg:h-full lg:min-h-0 lg:overflow-hidden">
      <UsLabTopBar
        underlying={underlying}
        universeSymbols={universeSymbols}
        onSelectUnderlying={handleSelectUnderlying}
        baseSpot={baseSpot}
        quoteDelayed={quoteDelayed}
        quoteDelayMins={quoteDelayMins}
        preset={preset}
        onSelectPreset={handleSelectPreset}
        strategies={strategies}
        selectedStrategyId={selectedStrategyId}
        onLoadTemplate={handleLoadTemplate}
        onOpenSaveTemplate={() => {
          if (!accessToken) {
            redirectToLogin("登录后可保存期权策略模板");
            return;
          }
          setTemplateDialogMode("save");
        }}
        onOpenDeleteTemplate={() => setTemplateDialogMode("delete")}
        onRecordToLedger={() => void handleRecordToLedger()}
        recordingBusy={recordingBusy}
        legsCount={legs.length}
        onBackToOptions={() => setActiveView("us_options")}
      />

      <div className="grid min-h-0 flex-1 grid-cols-1 gap-2 lg:grid-cols-12">
        <div className="flex min-h-0 flex-col gap-2 overflow-hidden lg:col-span-7">
          <UsLabSlidersAndMetrics
            baseSpot={baseSpot}
            spotShiftPct={spotShiftPct}
            setSpotShiftPct={setSpotShiftPct}
            ivShiftPct={ivShiftPct}
            setIvShiftPct={setIvShiftPct}
            dteOffset={dteOffset}
            setDteOffset={setDteOffset}
            maxDte={maxDte}
            simResult={simResult}
          />
          <div className="min-h-[185px] flex-1">
            <UsPayoffChart simResult={simResult} dteOffset={dteOffset} loading={simLoading} />
          </div>
          <UsLabLegBuilder
            legs={legs}
            expirations={expirations}
            activeExpiration={activeExpiration}
            setActiveExpiration={setActiveExpiration}
            chainContracts={chainContracts}
            onAddLeg={handleAddLeg}
            onAddFromChain={handleAddFromChain}
            onUpdateLeg={updateLeg}
            onRemoveLeg={(id) => {
              hasUserEditedLegsRef.current = true;
              pendingPresetSyncRef.current = null;
              setLegs((prev) => prev.filter((x) => x.id !== id));
            }}
          />
        </div>

        <div className="min-h-[260px] overflow-hidden lg:col-span-5 lg:min-h-0">
          <UsPositionLedgerPanel refreshSignal={ledgerRefreshSignal} />
        </div>
      </div>

      <UsLabSaveTemplateDialog
        mode={templateDialogMode}
        defaultName={strategyName}
        targetTemplateName={selectedTemplateObj?.strategy_name}
        busy={templateBusy}
        onClose={() => setTemplateDialogMode(null)}
        onSave={handleSaveTemplate}
        onDelete={handleDeleteTemplate}
      />
    </div>
  );
}
