"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Award, BellRing, Flame, MessageSquare, RefreshCw, ShieldCheck, Sliders, Trophy } from "lucide-react";
import { CopilotSpark } from "@/components/workstation/CopilotStart";
import { KolLeaderboardPanel } from "@/components/kol/KolLeaderboardPanel";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { FetchingBar } from "@/components/shared/FetchingBar";
import { briefingQuery } from "@/lib/workspaceQueries";
import { useSheetField } from "@/hooks/useSheetField";
import { useResearchActions } from "./useResearchActions";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useIntelFollows } from "@/hooks/useIntelFollows";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { AgentCatalystItem, AgentPickItem } from "@/types/tradingAgent";
import { IntelFollowsDrawer } from "./IntelFollowsDrawer";
import { stockFromLink } from "@/lib/decisionSource";
import { useWarRoomAdvisor } from "./useWarRoomAdvisor";
import { WarRoomAdvisorDrawer } from "./WarRoomAdvisorDrawer";
import { WarRoomDrawerModal, type WarRoomDrawerTab } from "./WarRoomDrawerModal";
import { WarRoomFeedTab } from "./WarRoomFeedTab";
import { WarRoomOverviewTab } from "./WarRoomOverviewTab";
import { resolveIntelHubTab, shortCode, type IntelHubTab } from "./warRoomFormat";

export function AgentWarRoomWorkspace() {
  const owner = useAuthStore((s) => s.accessToken ? s.authUser?.user_id : undefined);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  return <ResearchRoom key={String(hidden) + "/" + (owner || "guest")} hidden={hidden} />;
}

function ResearchRoom({ hidden }: { hidden: boolean }) {
  const searchParams = useSearchParams();
  const urlSymbol = stockFromLink(searchParams);
  const urlMode = searchParams?.get("mode") ?? "";

  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();
  const { follows, unreadCount } = useIntelFollows();

  const [followsOpen, setFollowsOpen] = useState(false);

  const [activeTab, setActiveTab] = useSheetField<IntelHubTab>(
    "agent/tab/" + urlMode + "/" + urlSymbol,
    resolveIntelHubTab(urlMode)
  );
  const [feedCat, setFeedCat] = useSheetField("agent/category", "ALL");
  const owner = !hidden && accessToken ? authUser?.user_id ?? null : null;
  const {
    data: bundle,
    isFetching: loading,
    isError,
    refetch: loadBundle,
  } = useQuery({
    ...briefingQuery(owner, accessToken),
    placeholderData: keepPreviousData,
  });
  const {
    proposals,
    byId,
    inbox,
    ledger,
    memories,
    ledgerError,
    actingKey,
    handlePickAction,
    handleResolveProposal,
    handleUpdateMemory,
    handleDirectAddPool,
    handleDirectAddWatchlist,
    handleNewProposal,
    loadSideData,
  } = useResearchActions();

  const [keyword, setKeyword] = useSheetField("agent/feed/search", "");
  const [term, setTerm] = useState(keyword.trim());
  useEffect(() => {
    const id = window.setTimeout(() => setTerm(keyword.trim()), 240);
    return () => window.clearTimeout(id);
  }, [keyword]);
  const pending = term !== keyword.trim();
  const feed = useQuery({
    queryKey: ["agent", "feed", owner, feedCat, term],
    placeholderData: keepPreviousData,
    queryFn: () => tradingAgentApi.getFeed({ category: feedCat, q: term, limit: 50 }),
    enabled: activeTab === "feed" && !pending,
    retry: false,
    staleTime: 20_000,
  });
  const feedItems = (feed.data ??
      (term ? [] : (bundle?.feed_preview ?? [])).filter((item) => feedCat === "ALL" || item.category === feedCat));

  const [chatPicks, setChatPicks] = useState<AgentPickItem[]>([]);
  const [chatCatalysts, setChatCatalysts] = useState<AgentCatalystItem[]>([]);
  const [focus, setFocus] = useSheetField("agent/focus/" + urlSymbol, { symbol: urlSymbol, name: "" });
  const { symbol: focusedSymbol, name: focusedName } = focus;
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<WarRoomDrawerTab>("briefs");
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
    enabled: !!chosen,
    retry: false,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
  const stockVerdict =
    verdict?.symbol === chosen && (!selectedPick || selectedPick.pick_id === verdict.pick?.pick_id) ? verdict : null;
  const syncFocusSymbol = useCallback(
    (symbol: string, name?: string) => {
      setFocus({ symbol, name: name ?? "" });
    },
    [setFocus]
  );

  const handleDiscoverPicks = useCallback((pks: AgentPickItem[], cats: AgentCatalystItem[]) => {
    setChatPicks(pks);
    setChatCatalysts(cats);
  }, []);

  const handleAdvisorError = useCallback(
    (title: string, description?: string) => {
      pushToast({ title, description, tone: "danger" });
    },
    [pushToast]
  );

  const advisor = useWarRoomAdvisor({
    authenticated: Boolean(authUser),
    accessToken,
    focusedSymbol,
    onRequireLogin: openGuestAuthGate,
    onSyncFocusSymbol: syncFocusSymbol,
    onDiscoverPicks: handleDiscoverPicks,
    onNewProposal: handleNewProposal,
    onErrorToast: handleAdvisorError,
  });

  const { setAdvisorOpen } = advisor;
  useEffect(() => {
    if (urlMode === "advisor") {
      setAdvisorOpen(true);
    }
  }, [urlMode, setAdvisorOpen]);

  const handleJumpWatchChart = (sym: string) => {
    openFullWatch(sym);
  };

  const handleInspectStock = useCallback(
    (sym: string, queueCtx?: QuickViewQueueContext) => {
      openQuickView(sym, queueCtx);
    },
    [openQuickView]
  );

  const topTabs: UnderlineTabItem<IntelHubTab>[] = [
    {
      key: "overview",
      label: "研究总览",
      icon: <CopilotSpark size={14} />,
      badge: mergedPicks.length > 0 ? mergedPicks.length : null,
      tone: "optic",
    },
    {
      key: "kol",
      label: "选手热议",
      icon: <Award className="h-3.5 w-3.5" />,
      tone: "gold",
    },
    {
      key: "feed",
      label: "催化快讯",
      icon: <Flame className="h-3.5 w-3.5" />,
      badge: feedItems.length > 0 ? feedItems.length : null,
      tone: "up",
    },
  ];

  return (
    <div className="relative flex min-h-full w-full flex-col lg:h-full lg:overflow-hidden">
      <FetchingBar active={loading || readingVerdict || (activeTab === "feed" && (pending || feed.isFetching))} />
      <UnderlineTabs
        ariaLabel="情报主视图切换"
        items={topTabs}
        activeKey={activeTab}
        onChange={setActiveTab}
        className={`rounded-[var(--desk-round)] border border-hairline bg-panel ${activeTab === "overview" ? "!rounded-b-none" : ""}`}
        rightSlot={
          <div className="flex flex-wrap items-center gap-1.5 py-1">
            {owner && (
              <button
                type="button"
                onClick={() => {
                  setDrawerTab("proposals");
                  void loadSideData();
                  setDrawerOpen(true);
                }}
                aria-label="建议记录"
                className={"inline-flex h-7 items-center gap-1 rounded-[5px] border px-2 text-[11px] font-semibold hover:border-optic " +
                  (proposals.length ? "border-gold/40 bg-gold/10 text-gold" : "border-hairline bg-subtle text-ink1")}
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                {proposals.length ? "待确认 " + proposals.length + (inbox.pending.hasNextPage ? "+" : "") : "建议记录"}
              </button>
            )}

            <button
              type="button"
              onClick={() => setFollowsOpen(true)}
              title="查看我的关注与新动态提醒"
              className={`relative inline-flex h-7 items-center gap-1 rounded-[5px] border px-2.5 text-[11px] font-semibold transition-colors ${
                unreadCount > 0
                  ? "border-gold/60 bg-gold/15 text-gold hover:bg-gold/25"
                  : "border-hairline bg-subtle text-ink1 hover:border-optic"
              }`}
            >
              <BellRing className="h-3.5 w-3.5" />
              我的关注
              {unreadCount > 0 ? (
                <span className="font-mono-num rounded bg-up/10 px-1.5 text-[10px] font-bold text-up">
                  {unreadCount}
                </span>
              ) : (
                follows.length > 0 && (
                  <span className="font-mono-num rounded bg-panel px-1 text-[10px] text-ink2">{follows.length}</span>
                )
              )}
            </button>

            <button
              type="button"
              onClick={() => advisor.setAdvisorOpen(true)}
              className="inline-flex h-7 items-center gap-1.5 rounded-[5px] bg-optic px-3 text-xs font-semibold text-[var(--control-ink)] hover:brightness-105"
            >
              <MessageSquare className="h-3.5 w-3.5" />
              问参谋
              {advisor.streaming ? (
                <span className="h-2 w-2 animate-pulse rounded-full bg-[var(--control-ink)]" />
              ) : (
                advisor.turns.length > 0 && (
                  <span className="font-mono-num rounded border border-current px-1 text-[10px]">
                    {Math.ceil(advisor.turns.length / 2)}
                  </span>
                )
              )}
            </button>

            <button
              type="button"
              title="战绩复盘与错题本"
              aria-label="战绩复盘与错题本"
              onClick={() => {
                setDrawerTab("ledger");
                setDrawerOpen(true);
              }}
              className="rounded-[5px] border border-hairline bg-subtle p-1.5 text-ink2 transition-colors hover:border-optic hover:text-gold"
            >
              <Trophy className="h-3.5 w-3.5" />
            </button>

            <button
              type="button"
              title="个人风控与自动同步设置"
              aria-label="个人风控与自动同步设置"
              onClick={() => {
                setDrawerTab("profile");
                setDrawerOpen(true);
              }}
              className="relative rounded-[5px] border border-hairline bg-subtle p-1.5 text-ink2 transition-colors hover:border-optic hover:text-ink1"
            >
              <Sliders className="h-3.5 w-3.5" />
              {bundle?.profile?.auto_sync_enabled && (
                <span
                  className="absolute right-1 top-1 h-1.5 w-1.5 rounded-full bg-optic"
                  title="重点标的自动同步已开启"
                />
              )}
            </button>

            <button
              type="button"
              disabled={loading}
              title="刷新情报数据"
              aria-label="刷新情报数据"
              onClick={() => {
                if (activeTab === "feed" && !pending) void feed.refetch();
                void loadBundle();
                void loadSideData();
              }}
              className="rounded-[5px] border border-hairline bg-subtle p-1.5 text-ink2 transition-colors hover:border-optic hover:text-ink1 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
          </div>
        }
      />

      {(isError || (activeTab === "feed" && feed.isError)) && (
        <div
          role="status"
          className="flex items-center justify-between gap-2 border-x border-hairline bg-gold/10 px-4 py-1 text-xs text-gold"
        >
          {activeTab === "feed" && feed.isError
            ? "快讯暂时没有更新，仅展示已读取的同类消息。"
            : "简报读取失败，暂时只能使用已加载的资料。"}
          <button
            className="desk-button"
            onClick={() => (activeTab === "feed" && feed.isError ? void feed.refetch() : void loadBundle())}
          >
            重试
          </button>
        </div>
      )}
      {activeTab === "overview" && (
        <WarRoomOverviewTab
          gate={bundle?.market_gate}
          briefs={bundle?.briefs ?? []}
          catalysts={mergedCatalysts}
          picks={mergedPicks}
          loading={loading && !bundle}
          selectedPick={selectedPick}
          selectedCatalyst={selectedCatalyst}
          stockVerdict={stockVerdict}
          focusedSymbol={focusedSymbol}
          focusedName={focusedName}
          actingKey={actingKey}
          onSelectPick={(p) => syncFocusSymbol(p.symbol, p.name)}
          onPickAction={(p, act) => {
            void handlePickAction(p, act).then((done) => {
              if (!done || act !== "DISMISS") return;
              setChatPicks((rows) => rows.filter((x) => x.symbol !== p.symbol || x.trade_date !== p.trade_date));
              setFocus((f) => (f.symbol === p.symbol ? { symbol: "", name: "" } : f));
            });
          }}
          onDirectAddPool={(sym) => void handleDirectAddPool(sym)}
          onDirectAddWatchlist={(sym) => void handleDirectAddWatchlist(sym)}
          onInspectStock={handleInspectStock}
          onJumpWatchChart={handleJumpWatchChart}
          onAskFocusedStock={(sym, nm) =>
            advisor.openWithPrompt(
              `请详细分析 ${nm || shortCode(sym)} 的均线、筹码和龙虎榜。注明资料日期、风险和仍需核验的条件。`,
              sym,
              nm
            )
          }
          onAskPrompt={(prompt, symbol) => advisor.openWithPrompt(prompt, symbol || "")}
          onOpenBriefsDrawer={() => {
            setDrawerTab("briefs");
            setDrawerOpen(true);
          }}
          onSwitchTab={setActiveTab}
        />
      )}

      {activeTab === "kol" && (
        <div className="min-h-0 flex-1 overflow-hidden">
          <KolLeaderboardPanel
            embedded
            onInspectStock={handleInspectStock}
            onAskStock={(sym, nm) =>
              advisor.openWithPrompt(
                `请对照选手热议与量价记录，分析 ${nm || shortCode(sym)}，分开列出事实、观点与反证。`,
                sym,
                nm
              )
            }
          />
        </div>
      )}

      {activeTab === "feed" && (
        <WarRoomFeedTab
          feedItems={feedItems}
          feedCat={feedCat}
          catalysts={mergedCatalysts}
          loading={!feedItems.length && (pending || feed.isFetching)}
          failed={!pending && feed.isError}
          keyword={keyword}
          setKeyword={setKeyword}
          day={bundle?.market_gate.trade_date}
          onChangeFeedCat={setFeedCat}
          onAskAboutFeedItem={(item) =>
            advisor.openWithPrompt(
              `核对 ${item.published_at || item.trade_date} ${item.source_name} 的「${item.title.slice(0, 120)}」，列出相关股票、直接证据和待核实的影响。`,
              ""
            )
          }
          onAskAboutCatalyst={(cat) =>
            advisor.openWithPrompt(`检查 ${cat.trade_date} 事件「${cat.title}」与相关股票的直接证据和可能反证。`, "")
          }
          onAskGeneralPrompt={(prompt) => advisor.openWithPrompt(prompt, "")}
          onInspectStock={handleInspectStock}
          onSwitch={setActiveTab}
        />
      )}

      {/* Slide-out On-Demand AI Advisor Drawer */}
      <WarRoomAdvisorDrawer
        open={advisor.advisorOpen}
        onOpenChange={advisor.setAdvisorOpen}
        authenticated={Boolean(authUser)}
        focusedSymbol={focusedSymbol}
        focusedName={
          focusedName || (focusedSymbol && stockVerdict?.pick?.name) || (focusedSymbol ? selectedPick?.name : "") || ""
        }
        deepConsult={advisor.deepConsult}
        streaming={advisor.streaming}
        turns={advisor.turns}
        chatInput={advisor.chatInput}
        suggestions={byId}
        onChangeFocusedSymbol={(sym) => syncFocusSymbol(sym)}
        onClearFocusedSymbol={() => syncFocusSymbol("")}
        onToggleDeepConsult={advisor.setDeepConsult}
        onChangeChatInput={advisor.setChatInput}
        onSendMessage={(txt, sym) => void advisor.handleSendMessage(txt, sym)}
        onStopStreaming={advisor.stopStreaming}
        onClearTurns={advisor.clearTurns}
        onRequireLogin={() => openGuestAuthGate("登录后即可与交易参谋实时对话、自动核验并一键入池")}
        onSelectPick={(p) => {
          syncFocusSymbol(p.symbol, p.name);
          setActiveTab("overview");
          advisor.setAdvisorOpen(false);
        }}
        onPickAction={(p, act) => void handlePickAction(p, act)}
        onResolveProposal={handleResolveProposal}
        onCopyText={async (txt) => {
          try {
            await navigator.clipboard.writeText(txt);
            pushToast({ title: "已复制参谋结论", tone: "success" });
          } catch {
            pushToast({ title: "复制失败，请手动选中", tone: "warn" });
          }
        }}
      />

      {/* Secondary Toolbox Drawer (Briefs / Proposals / Ledger / Risk Profile) */}
      <WarRoomDrawerModal
        open={drawerOpen}
        activeTab={drawerTab}
        briefs={bundle?.briefs ?? []}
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

      {/* Followed Stocks / Seats / KOL Alerts Drawer */}
      <IntelFollowsDrawer
        open={followsOpen}
        onOpenChange={setFollowsOpen}
        onInspectKolAuthor={() => setActiveTab("kol")}
      />
    </div>
  );
}
