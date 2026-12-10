"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  Award,
  BellRing,
  Flame,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  Sliders,
  Sparkles,
  Trophy,
} from "lucide-react";
import { KolLeaderboardPanel } from "@/components/kol/KolLeaderboardPanel";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import { useQueryClient } from "@tanstack/react-query";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useIntelFollows } from "@/hooks/useIntelFollows";
import { api } from "@/lib/api";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  AgentBriefingsBundle,
  AgentCapitalTier,
  AgentCatalystItem,
  AgentEpisodicMemory,
  AgentLedgerScorecard,
  AgentPickItem,
  AgentProposalItem,
  AgentRawIntelItem,
  StockAgentVerdictPayload,
  UserTradingProfile,
} from "@/types/tradingAgent";
import { IntelFollowsDrawer } from "./IntelFollowsDrawer";
import { useWarRoomAdvisor } from "./useWarRoomAdvisor";
import { WarRoomAdvisorDrawer } from "./WarRoomAdvisorDrawer";
import { WarRoomDrawerModal, type WarRoomDrawerTab } from "./WarRoomDrawerModal";
import { WarRoomFeedTab } from "./WarRoomFeedTab";
import { WarRoomOverviewTab } from "./WarRoomOverviewTab";
import { resolveIntelHubTab, shortCode, type IntelHubTab } from "./warRoomFormat";

export function AgentWarRoomWorkspace() {
  const searchParams = useSearchParams();
  const urlSymbol = searchParams?.get("symbol") ?? "";
  const urlMode = searchParams?.get("mode") ?? "";

  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const applyRiskBook = useTerminalStore((s) => s.applyRiskBook);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();
  const queryClient = useQueryClient();
  const { follows, unreadCount } = useIntelFollows();

  const [followsOpen, setFollowsOpen] = useState(false);

  const [activeTab, setActiveTab] = useState<IntelHubTab>(() => resolveIntelHubTab(urlMode));
  const [bundle, setBundle] = useState<AgentBriefingsBundle | null>(null);
  const [loading, setLoading] = useState(true);
  const [feedCat, setFeedCat] = useState("ALL");
  const [feedItems, setFeedItems] = useState<AgentRawIntelItem[]>([]);

  const [chatPicks, setChatPicks] = useState<AgentPickItem[]>([]);
  const [chatCatalysts, setChatCatalysts] = useState<AgentCatalystItem[]>([]);
  const [focusedSymbol, setFocusedSymbol] = useState(urlSymbol);
  const [focusedName, setFocusedName] = useState("");
  const [stockVerdict, setStockVerdict] = useState<StockAgentVerdictPayload | null>(null);
  const [actingKey, setActingKey] = useState("");

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<WarRoomDrawerTab>("briefs");
  const [proposals, setProposals] = useState<AgentProposalItem[]>([]);
  const [resolvedProposalIds, setResolvedProposalIds] = useState<
    Record<string, "ACCEPT" | "REJECT">
  >({});
  const [ledger, setLedger] = useState<AgentLedgerScorecard | null>(null);
  const [memories, setMemories] = useState<AgentEpisodicMemory[]>([]);
  const [profile, setProfile] = useState<UserTradingProfile | null>(null);
  const [savingProfile, setSavingProfile] = useState(false);

  useEffect(() => {
    if (urlSymbol) setFocusedSymbol(urlSymbol);
  }, [urlSymbol]);

  useEffect(() => {
    setActiveTab(resolveIntelHubTab(urlMode));
  }, [urlMode]);

  const loadBundle = useCallback(async () => {
    setLoading(true);
    try {
      const data = await tradingAgentApi.getBriefingsLatest(accessToken);
      setBundle(data);
      setProfile(data.profile);
      if (!urlSymbol && data.picks[0]) {
        setFocusedSymbol((prev) => {
          if (prev) return prev;
          setFocusedName(data.picks[0].name);
          return data.picks[0].symbol;
        });
      }
    } catch (err) {
      pushToast({
        title: "加载情报页面失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setLoading(false);
    }
  }, [accessToken, pushToast, urlSymbol]);

  const loadSideData = useCallback(async () => {
    try {
      const [led, mems] = await Promise.all([
        tradingAgentApi.getLedger(accessToken, 25),
        tradingAgentApi.getMemories(accessToken),
      ]);
      setLedger(led);
      setMemories(mems);
      if (authUser) {
        const props = await tradingAgentApi.listProposals("PENDING", accessToken);
        setProposals(props);
      }
    } catch {
      // Keep existing state safely
    }
  }, [accessToken, authUser]);

  useEffect(() => {
    void loadBundle();
  }, [loadBundle]);

  useEffect(() => {
    void loadSideData();
  }, [loadSideData]);

  useEffect(() => {
    tradingAgentApi
      .getFeed({ category: feedCat, limit: 50 })
      .then(setFeedItems)
      .catch(() => {
        if (bundle?.feed_preview) setFeedItems(bundle.feed_preview);
      });
  }, [feedCat, bundle?.feed_preview]);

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
      (!focusedSymbol ? mergedPicks[0] ?? null : null),
    [mergedPicks, focusedSymbol]
  );

  const selectedCatalyst = useMemo(
    () =>
      mergedCatalysts.find((c) => c.catalyst_id === selectedPick?.catalyst_id) ??
      mergedCatalysts[0] ??
      null,
    [mergedCatalysts, selectedPick]
  );

  useEffect(() => {
    if (!focusedSymbol || selectedPick) {
      setStockVerdict(null);
      return;
    }
    let cancelled = false;
    tradingAgentApi
      .getStockVerdict(focusedSymbol, accessToken)
      .then((res) => {
        if (cancelled) return;
        setStockVerdict(res);
        if (res.pick?.name) setFocusedName(res.pick.name);
      })
      .catch(() => {
        if (!cancelled) setStockVerdict(null);
      });
    return () => {
      cancelled = true;
    };
  }, [focusedSymbol, selectedPick, accessToken]);

  const syncFocusSymbol = useCallback((sym: string, name?: string) => {
    setFocusedSymbol(sym);
    setFocusedName(name ?? "");
  }, []);

  const handleDiscoverPicks = useCallback(
    (pks: AgentPickItem[], cats: AgentCatalystItem[]) => {
      if (pks.length > 0) {
        setChatPicks(pks);
        setFocusedSymbol(pks[0].symbol);
        setFocusedName(pks[0].name);
      }
      if (cats.length > 0) setChatCatalysts(cats);
    },
    []
  );

  const handleNewProposal = useCallback((prop: AgentProposalItem) => {
    setProposals((prev) => [
      prop,
      ...prev.filter((x) => x.proposal_id !== prop.proposal_id),
    ]);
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

  const syncGlobalUserStores = useCallback(async () => {
    if (!accessToken) return;
    await queryClient.invalidateQueries({ queryKey: ["user", "session-bundle"] });
    try {
      const [wl, pool, rules, rb] = await Promise.all([
        api.getWatchlist(accessToken),
        api.getResearchPool(accessToken),
        api.getMonitorRules(accessToken),
        api.getRiskBook(accessToken),
      ]);
      setWatchlist(wl.groups, wl.items);
      setResearchPool(pool);
      setMonitorRules(rules);
      applyRiskBook(rb);
    } catch {
      // ignore transient sync lag; query invalidation will retry
    }
  }, [accessToken, queryClient, setWatchlist, setResearchPool, setMonitorRules, applyRiskBook]);

  const handlePickAction = async (
    pick: AgentPickItem,
    action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST" | "DISMISS"
  ) => {
    if (!authUser || !accessToken) {
      openGuestAuthGate("登录后可一键加入明日作战池或自选分组");
      return;
    }
    const key = `${pick.pick_id}:${action}`;
    setActingKey(key);
    try {
      await tradingAgentApi.pickAction(pick.pick_id, { action, group_name: "AI精选" }, accessToken);
      const labelMap = {
        ADD_RESEARCH_POOL: `已将 ${pick.name} 加入明日作战池`,
        ADD_WATCHLIST: `已将 ${pick.name} 加入「AI精选」自选`,
        DISMISS: `已忽略 ${pick.name}`,
      };
      pushToast({ title: labelMap[action], tone: "success" });
      if (action === "ADD_RESEARCH_POOL" || action === "ADD_WATCHLIST") {
        void syncGlobalUserStores();
      } else if (action === "DISMISS") {
        void loadBundle();
      }
    } catch (err) {
      pushToast({
        title: "操作失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setActingKey("");
    }
  };

  const handleDirectAddPool = async (symbol: string) => {
    if (!authUser || !accessToken) {
      openGuestAuthGate("登录后可一键加入明日作战池");
      return;
    }
    try {
      const updated = await api.addResearchPool(accessToken, [symbol], "情报作战室");
      setResearchPool(updated);
      void queryClient.invalidateQueries({ queryKey: ["user", "session-bundle"] });
      pushToast({ title: `已将 ${shortCode(symbol)} 加入明日作战池`, tone: "success" });
    } catch (err) {
      pushToast({ title: "加入作战池失败", description: String(err), tone: "danger" });
    }
  };

  const handleDirectAddWatchlist = async (symbol: string) => {
    if (!authUser || !accessToken) {
      openGuestAuthGate("登录后可一键加入「AI精选」自选");
      return;
    }
    try {
      const wl = await api.addWatchlist(accessToken, symbol, "AI精选");
      setWatchlist(wl.groups, wl.items);
      void queryClient.invalidateQueries({ queryKey: ["user", "session-bundle"] });
      pushToast({ title: `已将 ${shortCode(symbol)} 加入「AI精选」自选`, tone: "success" });
    } catch (err) {
      pushToast({ title: "加入自选失败", description: String(err), tone: "danger" });
    }
  };

  const handleResolveProposal = async (
    proposalId: string,
    decision: "ACCEPT" | "MODIFY_ACCEPT" | "REJECT",
    payloadOverride?: Record<string, unknown>
  ) => {
    if (!authUser || !accessToken) {
      openGuestAuthGate("登录后可审批并写回作战提案");
      return;
    }
    try {
      await tradingAgentApi.resolveProposal(
        proposalId,
        { decision, payload_override: payloadOverride },
        accessToken
      );
      setProposals((prev) => prev.filter((p) => p.proposal_id !== proposalId));
      setResolvedProposalIds((prev) => ({
        ...prev,
        [proposalId]: decision === "REJECT" ? "REJECT" : "ACCEPT",
      }));
      if (decision !== "REJECT") {
        void syncGlobalUserStores();
      }
      pushToast({
        title:
          decision === "MODIFY_ACCEPT"
            ? "已按修改后参数采纳并写回系统"
            : decision === "ACCEPT"
            ? "已一键采纳并写回系统"
            : "已忽略该提案",
        tone: decision === "REJECT" ? "info" : "success",
      });
    } catch (err) {
      pushToast({
        title: "审批提案失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    }
  };

  const handleUpdateMemory = async (
    memoryId: string,
    patch: { is_active?: boolean; weight?: number }
  ) => {
    if (!authUser || !accessToken) {
      openGuestAuthGate("登录后可调整错题记忆启停与权重");
      return;
    }
    try {
      const updated = await tradingAgentApi.updateMemory(memoryId, patch, accessToken);
      setMemories((prev) =>
        prev.map((m) =>
          m.memory_id === memoryId
            ? { ...m, is_active: updated.is_active, weight: updated.weight }
            : m
        )
      );
      pushToast({
        title:
          patch.is_active !== undefined
            ? updated.is_active
              ? "已重新启用该复盘错题记忆"
              : "已停用该复盘错题记忆"
            : `已更新复盘记忆权重为 ${updated.weight}`,
        tone: "success",
      });
    } catch (err) {
      pushToast({
        title: "更新复盘错题记忆失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    }
  };

  const handleSaveProfile = async () => {
    if (!authUser || !profile) {
      openGuestAuthGate("登录后可保存个人风控与自动同步规则");
      return;
    }
    setSavingProfile(true);
    try {
      const saved = await tradingAgentApi.updateProfile(
        {
          capital_tier: profile.capital_tier as AgentCapitalTier,
          max_single_pos_pct: profile.max_single_pos_pct,
          watchlist_retention_days: profile.watchlist_retention_days,
          auto_sync_enabled: profile.auto_sync_enabled,
          sync_watchlist: profile.sync_watchlist,
          sync_research_pool: profile.sync_research_pool,
          sync_review_plan: profile.sync_review_plan,
        },
        accessToken
      );
      setProfile(saved);
      pushToast({ title: "个人风控与自动同步设置已保存", tone: "success" });
      void loadBundle();
    } catch (err) {
      pushToast({
        title: "保存设置失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setSavingProfile(false);
    }
  };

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
      label: "今日总览",
      icon: <Sparkles className="h-3.5 w-3.5" />,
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
    <div className="flex min-h-full w-full flex-col bg-canvas lg:h-full lg:overflow-hidden">
      {/* Minimalist Top Bar: 3 Primary Perspectives + On-Demand Actions */}
      <UnderlineTabs
        ariaLabel="情报主视图切换"
        items={topTabs}
        activeKey={activeTab}
        onChange={setActiveTab}
        className="shrink-0 bg-panel px-4"
        rightSlot={
          <div className="flex items-center gap-1.5 py-1.5">
            {proposals.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setDrawerTab("proposals");
                  setDrawerOpen(true);
                }}
                className="inline-flex items-center gap-1 rounded-full border border-gold/50 bg-gold/15 px-2.5 py-1 text-[11px] font-bold text-gold transition-colors hover:bg-gold hover:text-slate-950"
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                待确认 ({proposals.length})
              </button>
            )}

            <button
              type="button"
              onClick={() => setFollowsOpen(true)}
              title="查看我的关注与新动态提醒"
              className={`relative inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                unreadCount > 0
                  ? "border-gold/60 bg-gold/15 text-gold hover:bg-gold/25"
                  : "border-hairline bg-subtle text-ink1 hover:border-optic"
              }`}
            >
              <BellRing className="h-3.5 w-3.5" />
              我的关注
              {unreadCount > 0 ? (
                <span className="font-mono-num rounded-full bg-up px-1.5 py-0.2 text-[9.5px] font-bold text-white">
                  {unreadCount}
                </span>
              ) : (
                follows.length > 0 && (
                  <span className="font-mono-num rounded bg-panel px-1 text-[10px] text-ink2">
                    {follows.length}
                  </span>
                )
              )}
            </button>

            <button
              type="button"
              onClick={() => advisor.setAdvisorOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-optic px-3 py-1 text-[11.5px] font-bold text-slate-950 transition-opacity hover:opacity-90"
            >
              <MessageSquare className="h-3.5 w-3.5" />
              问参谋
              {advisor.streaming ? (
                <span className="h-2 w-2 animate-pulse rounded-full bg-slate-950" />
              ) : (
                advisor.turns.length > 0 && (
                  <span className="font-mono-num rounded bg-slate-950/15 px-1 text-[10px]">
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
              className="rounded-lg border border-hairline bg-subtle p-1.5 text-ink2 transition-colors hover:border-optic hover:text-gold"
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
              className="relative rounded-lg border border-hairline bg-subtle p-1.5 text-ink2 transition-colors hover:border-optic hover:text-ink1"
            >
              <Sliders className="h-3.5 w-3.5" />
              {profile?.auto_sync_enabled && (
                <span
                  className="absolute right-1 top-1 h-1.5 w-1.5 rounded-full bg-optic"
                  title="S级自动同步已开启"
                />
              )}
            </button>

            <button
              type="button"
              disabled={loading}
              title="刷新情报数据"
              aria-label="刷新情报数据"
              onClick={() => {
                void loadBundle();
                void loadSideData();
              }}
              className="rounded-lg border border-hairline bg-subtle p-1.5 text-ink2 transition-colors hover:border-optic hover:text-ink1 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
          </div>
        }
      />

      {/* Primary Perspective Body */}
      {activeTab === "overview" && (
        <WarRoomOverviewTab
          gate={bundle?.market_gate}
          briefs={bundle?.briefs ?? []}
          catalysts={mergedCatalysts}
          picks={mergedPicks}
          loading={loading}
          selectedPick={selectedPick}
          selectedCatalyst={selectedCatalyst}
          stockVerdict={stockVerdict}
          focusedSymbol={focusedSymbol}
          focusedName={focusedName}
          actingKey={actingKey}
          onSelectPick={(p) => syncFocusSymbol(p.symbol, p.name)}
          onPickAction={(p, act) => void handlePickAction(p, act)}
          onDirectAddPool={(sym) => void handleDirectAddPool(sym)}
          onDirectAddWatchlist={(sym) => void handleDirectAddWatchlist(sym)}
          onInspectStock={handleInspectStock}
          onJumpWatchChart={handleJumpWatchChart}
          onAskFocusedStock={(sym, nm) =>
            advisor.openWithPrompt(
              `请详细分析 ${nm || shortCode(sym)} 的均线筹码、龙虎榜与拥挤度，并帮我生成明日低吸计划与止损提醒提案`,
              sym,
              nm
            )
          }
          onAskPrompt={(prompt) => advisor.openWithPrompt(prompt, "")}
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
                `请结合最新选手热议与盘面量价，帮我诊断 ${nm || shortCode(sym)} 的低吸与风控点位`,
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
          loading={loading}
          onChangeFeedCat={setFeedCat}
          onAskAboutFeedItem={(item) =>
            advisor.openWithPrompt(
              `结合这条催化快讯，帮我筛出受益核心标的并给出低吸与止损位：「${item.title.slice(0, 60)}」`,
              ""
            )
          }
          onAskAboutCatalyst={(cat) =>
            advisor.openWithPrompt(
              `围绕主线催化「${cat.title}」，帮我筛出核心受益标的并给出低吸与止损位`,
              ""
            )
          }
          onAskGeneralPrompt={(prompt) => advisor.openWithPrompt(prompt, "")}
          onInspectStock={handleInspectStock}
          onJumpWatchChart={handleJumpWatchChart}
        />
      )}

      {/* Slide-out On-Demand AI Advisor Drawer */}
      <WarRoomAdvisorDrawer
        open={advisor.advisorOpen}
        onOpenChange={advisor.setAdvisorOpen}
        authenticated={Boolean(authUser)}
        focusedSymbol={focusedSymbol}
        focusedName={focusedName || selectedPick?.name || ""}
        deepConsult={advisor.deepConsult}
        streaming={advisor.streaming}
        turns={advisor.turns}
        chatInput={advisor.chatInput}
        resolvedProposalIds={resolvedProposalIds}
        onChangeFocusedSymbol={(sym) => syncFocusSymbol(sym)}
        onClearFocusedSymbol={() => syncFocusSymbol("")}
        onToggleDeepConsult={advisor.setDeepConsult}
        onChangeChatInput={advisor.setChatInput}
        onSendMessage={(txt, sym) => void advisor.handleSendMessage(txt, sym)}
        onStopStreaming={advisor.stopStreaming}
        onClearTurns={advisor.clearTurns}
        onRequireLogin={() =>
          openGuestAuthGate("登录后即可与交易参谋实时对话、自动核验并一键入池")
        }
        onSelectPick={(p) => syncFocusSymbol(p.symbol, p.name)}
        onPickAction={(p, act) => void handlePickAction(p, act)}
        onResolveProposal={(pid, dec) => void handleResolveProposal(pid, dec)}
        onCopyText={(txt) => {
          void navigator.clipboard
            .writeText(txt)
            .then(() => pushToast({ title: "已复制参谋结论", tone: "success" }))
            .catch(() => pushToast({ title: "复制失败，请手动选中", tone: "warn" }));
        }}
      />

      {/* Secondary Toolbox Drawer (Briefs / Proposals / Ledger / Risk Profile) */}
      <WarRoomDrawerModal
        open={drawerOpen}
        activeTab={drawerTab}
        briefs={bundle?.briefs ?? []}
        proposals={proposals}
        ledger={ledger}
        memories={memories}
        profile={profile}
        savingProfile={savingProfile}
        authenticated={Boolean(authUser)}
        isAdmin={authUser?.role === "admin"}
        onOpenChange={setDrawerOpen}
        onChangeTab={setDrawerTab}
        onChangeProfile={setProfile}
        onSaveProfile={() => void handleSaveProfile()}
        onResolveProposal={(pid, dec, ov) => void handleResolveProposal(pid, dec, ov)}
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
