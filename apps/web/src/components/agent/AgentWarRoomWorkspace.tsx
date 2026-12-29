"use client";

import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Award, Clock, Flame, MessageSquare, ShieldCheck } from "lucide-react";
import { keepPreviousData, useIsFetching, useQuery, useQueryClient } from "@tanstack/react-query";
import { CopilotSpark } from "@/components/workstation/CopilotStart";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import { FetchingBar } from "@/components/shared/FetchingBar";
import { setFilters } from "@/components/theme/discoveryRoute";
import { briefingQuery } from "@/lib/workspaceQueries";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { AgentPickItem } from "@/types/tradingAgent";
import { stockFromLink } from "@/lib/decisionSource";
import { useWorkspaceAdvisor } from "./useWorkspaceAdvisor";
import { WarRoomDrawerModal, type WarRoomDrawerTab } from "./WarRoomDrawerModal";
import { WarRoomOverviewTab } from "./WarRoomOverviewTab";
import { AgentBriefsWorkspace } from "./AgentBriefsWorkspace";
import { AgentIntelPanels } from "./AgentIntelPanels";
import { AgentMoreMenu } from "./AgentMoreMenu";
import { shortCode } from "./warRoomFormat";

export type AgentTab = "picks" | "briefs" | "feed" | "kol";

export function resolveAgentTab(params: Pick<URLSearchParams, "get">): AgentTab {
  const tab = (params.get("tab") ?? "").toLowerCase();
  if (tab === "briefs" || tab === "feed" || tab === "kol" || tab === "picks") return tab;
  if (params.get("job_id") || params.get("job")) return "briefs";
  const mode = (params.get("mode") ?? "").toLowerCase();
  if (mode === "brief" || mode === "briefs") return "briefs";
  if (mode === "feed" || mode === "kol") return mode;
  return "picks";
}

export function AgentWarRoomWorkspace() {
  const owner = useAuthStore((s) => (s.accessToken ? s.authUser?.user_id : null));
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  return <ResearchRoom key={String(hidden) + "/" + (owner || "guest")} hidden={hidden} />;
}

function ResearchRoom({ hidden }: { hidden: boolean }) {
  const searchParams = useSearchParams();
  const urlSymbol = stockFromLink(searchParams);
  const urlMode = searchParams?.get("mode") ?? "";
  const urlJobId = (searchParams?.get("job_id") ?? searchParams?.get("job") ?? "").trim() || null;
  const urlRevision = (searchParams?.get("revision") ?? searchParams?.get("version") ?? "").trim() || null;

  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const client = useQueryClient();
  const activeTab = resolveAgentTab(searchParams);
  const setActiveTab = (tab: AgentTab) =>
    setFilters({
      mode: null,
      tab: tab === "picks" ? null : tab,
      ...(tab !== "briefs" ? { job_id: null, job: null, revision: null, version: null } : {}),
      ...(tab !== "kol" ? { sub: null, view: null, author: null } : {}),
    });

  const owner = !hidden && accessToken ? (authUser?.user_id ?? null) : null;
  const briefingOpts = briefingQuery(owner, accessToken);
  const {
    data: bundle,
    dataUpdatedAt: bundleUpdatedAt,
    isFetching: loading,
    isError,
    refetch: loadBundle,
  } = useQuery({
    ...briefingOpts,
    placeholderData: keepPreviousData,
  });
  const bundleState = client.getQueryState(briefingOpts.queryKey);
  const refreshEpoch = (bundleState?.dataUpdateCount ?? 0) + (bundleState?.errorUpdateCount ?? 0) + (bundleUpdatedAt ? 0 : 0);
  const fetchingIntel = useIsFetching({ queryKey: ["intel"] });
  const {
    advisor,
    actions,
    renderAdvisor,
    focusedSymbol,
    focusedName,
    syncFocusSymbol,
    chatPicks,
    chatCatalysts,
    dismissPick,
  } = useWorkspaceAdvisor("agent", urlSymbol);
  const {
    proposals,
    inbox,
    ledger,
    memories,
    ledgerError,
    actingKey,
    handlePickAction,
    handleUpdateMemory,
    handleDirectAddPool,
    handleDirectAddWatchlist,
    loadSideData,
  } = actions;

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<WarRoomDrawerTab>("proposals");
  const mergedPicks = useMemo(() => {
    const map = new Map<string, AgentPickItem>();
    for (const p of chatPicks) map.set(p.symbol.toUpperCase(), p);
    for (const p of bundle?.picks ?? []) {
      if (!map.has(p.symbol.toUpperCase())) map.set(p.symbol.toUpperCase(), p);
    }
    return Array.from(map.values());
  }, [chatPicks, bundle?.picks]);

  const mergedCatalysts = useMemo(
    () => [...chatCatalysts, ...(bundle?.catalysts ?? [])],
    [chatCatalysts, bundle?.catalysts]
  );

  const selectedPick = useMemo(
    () =>
      mergedPicks.find((p) => p.symbol.toUpperCase() === focusedSymbol.toUpperCase()) ??
      (!focusedSymbol ? (mergedPicks[0] ?? null) : null),
    [mergedPicks, focusedSymbol]
  );

  const selectedCatalyst = useMemo(
    () => mergedCatalysts.find((c) => c.catalyst_id === selectedPick?.catalyst_id) ?? null,
    [mergedCatalysts, selectedPick]
  );

  const chosen = selectedPick?.symbol || focusedSymbol;
  const { data: verdict, isFetching: readingVerdict } = useQuery({
    placeholderData: keepPreviousData,
    queryKey: ["agent", "verdict", owner, chosen, selectedPick?.pick_id],
    queryFn: () => tradingAgentApi.getStockVerdict(chosen, owner ? accessToken : null, selectedPick?.pick_id),
    enabled: activeTab === "picks" && !!chosen,
    retry: false,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
  const stockVerdict =
    verdict?.symbol === chosen && (!selectedPick || selectedPick.pick_id === verdict.pick?.pick_id) ? verdict : null;
  const { setAdvisorOpen } = advisor;
  useEffect(() => {
    if (urlMode === "advisor") {
      syncFocusSymbol(urlSymbol);
      setAdvisorOpen(true);
    }
  }, [urlMode, urlSymbol, syncFocusSymbol, setAdvisorOpen]);

  function showDrawer(tab: WarRoomDrawerTab) {
    setDrawerTab(tab);
    setDrawerOpen(true);
    if (owner) void loadSideData();
  }

  const briefs = bundle?.briefs ?? [];
  const feedCount = bundle?.feed_preview?.length ?? null;
  const topTabs: UnderlineTabItem<AgentTab>[] = [
    { key: "picks", label: "今日精选", icon: <CopilotSpark size={14} />, badge: mergedPicks.length },
    { key: "briefs", label: "每日简报", icon: <Clock size={14} />, badge: briefs.length },
    { key: "feed", label: "催化快讯", icon: <Flame size={14} />, badge: feedCount },
    { key: "kol", label: "选手热议", icon: <Award size={14} /> },
  ];

  const busy = loading || readingVerdict || fetchingIntel > 0;

  return (
    <div
      data-agent-tab={activeTab}
      className="pgc-workspace-frame relative flex min-h-full w-full min-w-0 flex-col lg:h-full lg:overflow-hidden"
    >
      <FetchingBar active={busy} />
      <UnderlineTabs<AgentTab>
        ariaLabel="AI 情报室主视图"
        items={topTabs}
        activeKey={activeTab}
        onChange={setActiveTab}
        className="rounded-t-card border border-hairline bg-panel"
        rightSlot={
          <div className="ml-auto flex items-center gap-1.5 py-1">
            <button
              type="button"
              onClick={() => advisor.setAdvisorOpen(true)}
              className="inline-flex h-7 items-center gap-1.5 rounded-subtle bg-optic px-3 text-xs font-semibold text-[var(--control-ink)] hover:brightness-105"
            >
              <MessageSquare className="h-3.5 w-3.5" />
              问参谋
              {advisor.streaming ? (
                <span className="h-2 w-2 animate-pulse rounded-full bg-[var(--control-ink)]" />
              ) : (
                advisor.turns.length > 0 && (
                  <span className="font-mono-num rounded-subtle border border-current px-1 text-[10px]">
                    {Math.ceil(advisor.turns.length / 2)}
                  </span>
                )
              )}
            </button>

            {owner && (
              <button
                type="button"
                onClick={() => showDrawer("proposals")}
                className={
                  "inline-flex h-7 items-center gap-1 rounded-subtle border px-2 text-[11px] font-semibold hover:border-optic " +
                  (proposals.length ? "border-gold/40 bg-gold/10 text-gold" : "border-hairline bg-subtle text-ink1")
                }
              >
                <ShieldCheck size={14} />
                {proposals.length ? (
                  <>
                    待确认{" "}
                    <span className="font-mono-num">
                      {proposals.length}
                      {inbox.pending.hasNextPage && "+"}
                    </span>
                  </>
                ) : (
                  "建议记录"
                )}
              </button>
            )}
            <AgentMoreMenu
              synced={!!bundle?.profile?.auto_sync_enabled}
              showDrawer={showDrawer}
              loading={busy}
              refresh={() => {
                void loadBundle();
                if (activeTab === "feed" || activeTab === "kol") {
                  void client.invalidateQueries({ queryKey: ["intel"] });
                }
                if (owner) void loadSideData();
              }}
            />
          </div>
        }
      />

      {isError && (activeTab === "picks" || activeTab === "briefs") && (
        <div
          role="status"
          className="flex items-center justify-between gap-2 border-x border-hairline bg-rail px-4 py-1 text-xs text-ink1"
        >
          简报和精选暂时无法更新。
          <button className="desk-button" onClick={() => void loadBundle()}>
            重试
          </button>
        </div>
      )}

      {activeTab === "briefs" ? (
        <AgentBriefsWorkspace
          briefs={briefs}
          picks={mergedPicks}
          catalysts={mergedCatalysts}
          loading={loading && !bundle}
          failed={isError}
          reportJobId={urlJobId}
          reportRevision={urlRevision}
          onCloseReport={() => setFilters({ job_id: null, job: null, revision: null, version: null })}
          onAsk={(prompt) => advisor.openWithPrompt(prompt, "")}
          onInspect={openQuickView}
          onPicks={() => setActiveTab("picks")}
        />
      ) : activeTab === "feed" || activeTab === "kol" ? (
        <AgentIntelPanels
          tab={activeTab}
          bundle={bundle}
          bundleError={isError}
          bundleLoading={loading}
          onRefreshBundle={() => void loadBundle()}
          onAskPrompt={(prompt, symbol, name) => advisor.openWithPrompt(prompt, symbol || "", name)}
          onInspectStock={openQuickView}
          onSwitchTab={(tab) => setActiveTab(tab)}
        />
      ) : (
        <WarRoomOverviewTab
          gate={bundle?.market_gate}
          catalysts={mergedCatalysts}
          picks={mergedPicks}
          loading={loading && !bundle}
          refreshEpoch={refreshEpoch}
          refreshFetching={loading}
          selectedPick={selectedPick}
          selectedCatalyst={selectedCatalyst}
          stockVerdict={stockVerdict}
          focusedSymbol={focusedSymbol}
          focusedName={focusedName}
          actingKey={actingKey}
          onSelectPick={(p) => syncFocusSymbol(p.symbol, p.name)}
          onPickAction={async (p, act) => {
            const done = Boolean(await handlePickAction(p, act));
            if (done && act === "DISMISS") dismissPick(p);
            return done;
          }}
          onDirectAddPool={(sym) => void handleDirectAddPool(sym)}
          onDirectAddWatchlist={(sym) => void handleDirectAddWatchlist(sym)}
          onInspectStock={openQuickView}
          onJumpWatchChart={openFullWatch}
          onAskFocusedStock={(sym, nm) =>
            advisor.openWithPrompt(
              `请详细分析 ${nm || shortCode(sym)} 的均线、筹码和龙虎榜。注明资料日期、风险和仍需核验的条件。`,
              sym,
              nm
            )
          }
          onAskPrompt={(prompt, symbol) => advisor.openWithPrompt(prompt, symbol || "")}
          onSwitchTab={(tab) => setActiveTab(tab)}
        />
      )}

      {renderAdvisor(
        (pick) => {
          syncFocusSymbol(pick.symbol, pick.name);
          setActiveTab("picks");
        },
        focusedSymbol ? stockVerdict?.pick?.name || selectedPick?.name : ""
      )}

      <WarRoomDrawerModal
        open={drawerOpen}
        activeTab={drawerTab}
        inbox={inbox}
        ledgerError={ledgerError}
        ledger={ledger}
        memories={memories}
        authenticated={Boolean(authUser)}
        isAdmin={authUser?.role === "admin"}
        onOpenChange={setDrawerOpen}
        onChangeTab={setDrawerTab}
        onUpdateMemory={(mid, patch) => void handleUpdateMemory(mid, patch)}
      />
    </div>
  );
}
