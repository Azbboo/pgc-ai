"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type {
  ApiUsLabLegInput,
  ApiUsStrategyItem,
} from "@pgc-ai/api-contract";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { ApiError } from "@/lib/httpClient";
import { usApi } from "@/lib/usApi";
import {
  buildPresetLegs,
  buildSimulateRequest,
  clampDteOffset,
  legsToStrategyPayload,
  matchStrategyPreset,
  normalizeLabLegs,
  US_STRATEGY_PRESETS,
  type EditableLabLeg,
  type UsStrategyPresetId,
} from "@/lib/usLabHelpers";
import { createBlankLabLeg, createLabLegFromContract, patchEditableLabLeg } from "@/lib/usLabLegOps";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { useLabPricing } from "./useLabPricing";
import { UsLabLegBuilder } from "./UsLabLegBuilder";
import { UsLabSaveTemplateDialog } from "./UsLabSaveTemplateDialog";
import { UsLabSlidersAndMetrics } from "./UsLabSlidersAndMetrics";
import { UsLabTopBar } from "./UsLabTopBar";
import { UsPayoffChart } from "./UsPayoffChart";
import { UsPositionLedgerPanel } from "./UsPositionLedgerPanel";

import { useSheetField } from "@/hooks/useSheetField";
import { returnToLab, type LabPlace } from "./labPlace";
import { useLabSimulation } from "./useLabSimulation";
import { usePaperOrder } from "./usePaperOrder";
import { daysToExpiry } from "./usSession";
import { validateCombination } from "./usLedgerEvidence";
import { UsLedgerConfirmation } from "./UsLedgerConfirmation";

import { labPreset, labReference } from "./labReference";
import {StressLab} from "./StressLab";

export function UsPayoffLabView() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  return <LabWorkspace key={owner ?? "guest"} />;
}

function LabWorkspace() {
  const privacy = useTerminalStore((s) => s.privacyMode);
  const selectedExpiration = useTerminalStore((s) => s.usSelectedExpiration);
  const usSelectedSymbol = useTerminalStore((s) => s.usSelectedSymbol);
  const setUsUniverse = useTerminalStore((s) => s.setUsUniverse);
  const setUsSelectedSymbol = useTerminalStore((s) => s.setUsSelectedSymbol);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const usLabDraft = useTerminalStore((s) => s.usLabDraft);
  const clearUsLabDraft = useTerminalStore((s) => s.clearUsLabDraft);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const accessToken = useAuthStore((s) => s.accessToken);
  const clearAuth = useAuthStore((s) => s.clearAuth);
  const redirectToLogin = useAuthRedirect();

  const initialUl = (usLabDraft?.underlying || usSelectedSymbol || "NVDA").trim().toUpperCase();
  const [underlying, setUnderlying] = useState(initialUl);
  const [saved, remember] = useSheetField<LabPlace | null>("us/lab/"+underlying,null);
  const [resume] = useState(() => returnToLab(saved,initialUl,!!usLabDraft));
  const [preset, setPreset] = useState<UsStrategyPresetId>(resume?.preset ?? "SINGLE");
  const [strategyName, setStrategyName] = useState(resume?.strategyName ?? `${initialUl} 单腿策略推演`);
  const [rawLegs, setLegs] = useState<EditableLabLeg[]>(() =>
    resume?.edited ?? buildPresetLegs(resume?.preset ?? "SINGLE", initialUl, 0, resume?.expiration ?? "")
  );

  const { day, baseSpot, label, setScenario, expirations, activeExpiration, setActiveExpiration, chain, loading, universe, restricted } =
    useLabPricing(underlying, usLabDraft?.legs[0]?.expiration || resume?.expiration || selectedExpiration);
  const legs = useMemo(() => rawLegs.map((leg) => ({
    ...leg, dte: Math.max(0, daysToExpiry(leg.expiration, day) ?? 0),
  })), [rawLegs, day]);
  const invalid = baseSpot < 0.01 || !Number.isFinite(baseSpot) ? "请输入假设标的基准价"
    : validateCombination(legs, underlying, day);

  const [spotShiftPct, setSpotShiftPct] = useState<number>(resume?.spotShiftPct ?? 0);
  const [ivShiftPct, setIvShiftPct] = useState<number>(resume?.ivShiftPct ?? 0);
  const [dteOffset, setDteOffset] = useState<number>(resume?.dteOffset ?? 0);

  const order = usePaperOrder(underlying, strategyName, legs, invalid);

  const [strategies, setStrategies] = useState<ApiUsStrategyItem[]>([]);
  const [selectedStrategyId, setSelectedStrategyId] = useState("");
  const [templateDialogMode, setTemplateDialogMode] = useState<"save" | "delete" | null>(null);
  const [templateBusy, setTemplateBusy] = useState(false);

  const lastDraftIdRef = useRef<string | null>(null);
  const hasUserEditedLegsRef = useRef<boolean>(!!resume?.edited);
  const pendingPresetSyncRef = useRef<string | null>(usLabDraft || resume?.edited ? null : initialUl);
  const activeExpirationRef = useRef(activeExpiration);
  activeExpirationRef.current = activeExpiration;

  useEffect(() => {
    if (universe.data) setUsUniverse(universe.data);
  }, [universe.data, setUsUniverse]);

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
      const loaded = normalizeLabLegs(usLabDraft.legs, ul, activeExpirationRef.current);
      const reference = usLabDraft.reference;
      setLegs(loaded.map(leg => ({ ...leg, reference, assumed: !reference || leg.assumed })));
      if (loaded[0]) setActiveExpiration(loaded[0].expiration, ul);
      setSpotShiftPct(0);
      setIvShiftPct(0);
      setDteOffset(0);
    }
    const timer = window.setTimeout(() => clearUsLabDraft(), 0);
    return () => window.clearTimeout(timer);
  }, [usLabDraft, setUsSelectedSymbol, clearUsLabDraft, setActiveExpiration]);

  useEffect(() => {
    if (loading || pendingPresetSyncRef.current !== underlying || hasUserEditedLegsRef.current || usLabDraft) return;
    pendingPresetSyncRef.current = null;
    setLegs(labPreset(preset, underlying, baseSpot, activeExpiration, chain));
  }, [loading, underlying, preset, baseSpot, activeExpiration, chain, usLabDraft]);

  useEffect(() => {
    if (usLabDraft || rawLegs.some(leg => leg.underlying !== underlying)) return;
    remember({underlying, strategyName, preset, expiration:activeExpiration, spotShiftPct, ivShiftPct, dteOffset,
      edited:hasUserEditedLegsRef.current ? rawLegs : null});
  },[remember,underlying,strategyName,preset,activeExpiration,spotShiftPct,ivShiftPct,dteOffset,rawLegs,usLabDraft]);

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

  const maxDte = useMemo(
    () => legs.length? Math.min(3650,...legs.map(l=>l.dte)):0,
    [legs]
  );

  useEffect(() => {
    setDteOffset((prev) => clampDteOffset(prev, maxDte));
  }, [maxDte]);

  const invalidShock=legs.some(l=>l.dte>dteOffset&&l.iv+ivShiftPct/100<=0);
  const request = useMemo(() => invalid || loading || invalidShock ? null :
    buildSimulateRequest(underlying, baseSpot, spotShiftPct, ivShiftPct, clampDteOffset(dteOffset, maxDte), legs),
    [invalid, invalidShock, loading, underlying, baseSpot, spotShiftPct, ivShiftPct, dteOffset, maxDte, legs]);
  const simulation = useLabSimulation(request);

  const universeSymbols = useMemo(() => {
    const symbols = (universe.data ?? []).filter((item) => item.enabled !== false).map((item) => item.symbol);
    return Array.from(new Set([underlying, ...symbols]));
  }, [universe.data, underlying]);

  const chainContracts = useMemo(
    () => (chain?.contracts ?? []).slice().sort((a, b) => a.strike - b.strike),
    [chain]
  );

  const handleSelectUnderlying = (nextUl: string) => {
    const clean = nextUl.trim().toUpperCase();
    if (!clean || clean === underlying) return;
    clearUsLabDraft();
    hasUserEditedLegsRef.current = false;
    pendingPresetSyncRef.current = clean;
    setSelectedStrategyId("");
    setUnderlying(clean);
    setUsSelectedSymbol(clean);
    setPreset("SINGLE");
    setStrategyName(`${clean} 单腿策略推演`);
    setLegs(buildPresetLegs("SINGLE", clean, 0, ""));
    setSpotShiftPct(0);
    setIvShiftPct(0);
    setDteOffset(0);
  };

  const handleSelectPreset = (nextPreset: UsStrategyPresetId) => {
    clearUsLabDraft();
    setSelectedStrategyId("");
    setPreset(nextPreset);
    if (nextPreset === "CUSTOM") {
      hasUserEditedLegsRef.current = true;
      pendingPresetSyncRef.current = null;
      return;
    }
    hasUserEditedLegsRef.current = false;
    const label = US_STRATEGY_PRESETS.find((p) => p.id === nextPreset)?.label ?? nextPreset;
    setStrategyName(`${underlying} ${label}`);
    setLegs(labPreset(nextPreset, underlying, baseSpot, activeExpiration, chain));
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
    const leg = createLabLegFromContract(found, underlying);
    if (!leg) return;
    hasUserEditedLegsRef.current = true;
    pendingPresetSyncRef.current = null;
    setPreset("CUSTOM");
    const reference = labReference(chain);
    setLegs((prev) => [...prev, { ...leg, reference, assumed: !reference }]);
  };

  const updateLeg = (id: string, patch: Partial<EditableLabLeg>) => {
    hasUserEditedLegsRef.current = true;
    pendingPresetSyncRef.current = null;
    setPreset("CUSTOM");
    setStrategyName(`${underlying} 自定义组合`);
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
    setUsSelectedSymbol(tpl.underlying);
    setPreset(matchStrategyPreset(tpl.strategy_type));
    setStrategyName(tpl.strategy_name);
    const loaded = normalizeLabLegs((tpl.legs ?? []) as ApiUsLabLegInput[], tpl.underlying, activeExpiration);
    setLegs(loaded.map((leg) => ({ ...leg, assumed: true })));
    if (loaded[0]) setActiveExpiration(loaded[0].expiration, tpl.underlying);
    setSpotShiftPct(0);
    setIvShiftPct(0);
    setDteOffset(0);
  };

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
      const created = await usApi.createStrategy(
        accessToken,
        legsToStrategyPayload(underlying, name, preset, notes, legs)
      );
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

  const backToOptions = () => {
    const store = useTerminalStore.getState();
    const first = legs[0];
    if (first && !invalid) {
      store.setUsCycleFilter("ALL");
      store.setUsSelectedExpiration(first.expiration);
      store.setUsSelectedContract(chainContracts.find((c) => c.occ_symbol === first.occ_symbol) ?? null);
    }
    setActiveView("us_options");
  };

  return (
    <div className="flex min-h-[calc(100dvh-100px)] w-full flex-col gap-1 bg-app text-xs lg:h-full lg:min-h-0 lg:overflow-y-auto">
      <UsLabTopBar
        compare={!privacy&&<StressLab key={underlying} symbol={underlying} name={strategyName} price={baseSpot}
          source={label} chain={chain} legs={legs} valid={!invalid&&!loading} day={day} shift={spotShiftPct} iv={ivShiftPct} days={dteOffset}/>}
        underlying={underlying}
        universeSymbols={universeSymbols}
        onSelectUnderlying={handleSelectUnderlying}
        baseSpot={baseSpot}
        quoteLabel={loading ? "正在核对报价…" : label}
        onChangeAssumption={value => {
          setScenario(value);
          if (!hasUserEditedLegsRef.current) {
            setLegs(labPreset(preset, underlying, value, activeExpiration, chain));
          }
        }}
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
        onRecordToLedger={() => void order.record()}
        recordingBusy={order.busy}
        legsCount={invalid || loading ? 0 : legs.length}
        onBackToOptions={backToOptions}
      />

      {restricted && <div role="status" className="flex items-center gap-3 rounded-xl bg-panel px-4 py-2 text-ink2">
        {universe.isError
          ? <>暂时无法核对行情范围，按手填假设推演。<button className="text-optic" onClick={()=>void universe.refetch()}>重新核对</button></>
          : <>{underlying} 不在当前核心池，仅按手填假设推演。</>}
      </div>}
      {order.confirming && (
        <UsLedgerConfirmation legs={legs} today={day} busy={order.busy} issue={order.issue}
          onConfirm={(reason) => void order.record(reason)} onDismiss={order.dismiss} />
      )}
      {loading ? null : invalid ? (
        <p role="status" className="shrink-0 rounded-lg bg-gold/10 px-4 py-2 text-gold">{invalid}。补齐后再推演和记账。</p>
      ) : legs.some((leg) => leg.assumed) && (
        <p role="status" className="shrink-0 border-b border-gold/20 bg-gold/10 px-4 py-1.5 text-xs text-gold">
          第 {legs.flatMap((leg, i) => leg.assumed ? [i + 1] : []).join("、")} 腿使用假设权利金或波动率。请在组合合约中核对，推演结果仅供模拟。
        </p>
      )}
      <div className="grid flex-1 grid-cols-1 gap-[var(--desk-gap)] lg:min-h-[650px] lg:grid-cols-[minmax(0,1fr)_minmax(355px,34%)] lg:grid-rows-[minmax(0,1fr)_auto]">
        <div className="flex min-w-0 flex-col rounded-[var(--desk-round)] bg-panel lg:row-span-2">
          <UsLabSlidersAndMetrics
            baseSpot={baseSpot}
            spotShiftPct={spotShiftPct}
            setSpotShiftPct={setSpotShiftPct}
            ivShiftPct={ivShiftPct}
            setIvShiftPct={setIvShiftPct}
            dteOffset={dteOffset}
            setDteOffset={setDteOffset}
            maxDte={maxDte}
            mixed={new Set(legs.map(l=>l.expiration)).size>1}
            simResult={simulation.result}
          />
          {!invalid && new Set(legs.map((leg) => leg.expiration)).size > 1 && (
            <p className="font-mono-num px-4 pb-2 text-[11px] text-ink2">
              跨期组合按首个到期日 {legs.map((leg) => leg.expiration).sort()[0]} 推演到期盈亏，后续合约按模型估值。
            </p>
          )}
          <div className="min-h-[270px] flex-1">
            {invalid || invalidShock ? <div className="grid h-full place-items-center text-ink2">{invalid?"等待核对组合合约":"调整后隐含波动率需大于零"}</div>
              : <UsPayoffChart simResult={simulation.result} dteOffset={dteOffset}
                  loading={loading || simulation.loading} onRetry={simulation.retry} />}
          </div>
        </div>
        <div className="min-w-0 overflow-hidden rounded-[var(--desk-round)] bg-panel max-lg:order-first lg:col-start-2 lg:row-start-1">
          <UsLabLegBuilder
            today={day}
            legs={legs}
            expirations={expirations}
            activeExpiration={activeExpiration}
            setActiveExpiration={date => {
              if (!hasUserEditedLegsRef.current) pendingPresetSyncRef.current = underlying;
              setActiveExpiration(date);
            }}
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

        <div className="h-[380px] min-w-0 overflow-hidden rounded-[var(--desk-round)] bg-panel lg:col-start-2 lg:row-start-2 lg:h-[clamp(300px,39vh,475px)]">
          <UsPositionLedgerPanel refreshSignal={order.refresh} />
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
