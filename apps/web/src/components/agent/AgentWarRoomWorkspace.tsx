"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  Award,
  Clock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Trophy,
} from "lucide-react";
import { api } from "@/lib/api";
import { KolLeaderboardPanel } from "@/components/kol/KolLeaderboardPanel";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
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
import { WarRoomChatPane } from "./WarRoomChatPane";
import { WarRoomConclusionPane } from "./WarRoomConclusionPane";
import { WarRoomDrawerModal, type WarRoomDrawerTab } from "./WarRoomDrawerModal";
import { WarRoomLeadsPane } from "./WarRoomLeadsPane";
import {
  shortCode,
  type PersonaViewCard,
  type WarRoomChatTurn,
} from "./warRoomFormat";

export function AgentWarRoomWorkspace() {
  const searchParams = useSearchParams();
  const urlSymbol = searchParams?.get("symbol") ?? "";
  const urlMode = searchParams?.get("mode") ?? "";

  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [bundle, setBundle] = useState<AgentBriefingsBundle | null>(null);
  const [loading, setLoading] = useState(true);
  const [feedCat, setFeedCat] = useState("ALL");
  const [feedItems, setFeedItems] = useState<AgentRawIntelItem[]>([]);

  // Unified focus & chat-discovered picks state
  const [chatPicks, setChatPicks] = useState<AgentPickItem[]>([]);
  const [chatCatalysts, setChatCatalysts] = useState<AgentCatalystItem[]>([]);
  const [focusedSymbol, setFocusedSymbol] = useState(urlSymbol);
  const [focusedName, setFocusedName] = useState("");
  const [stockVerdict, setStockVerdict] = useState<StockAgentVerdictPayload | null>(null);
  const [actingKey, setActingKey] = useState("");

  // Live SSE chat state
  const [deepConsult, setDeepConsult] = useState(true);
  const [chatInput, setChatInput] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [turns, setTurns] = useState<WarRoomChatTurn[]>([]);
  const abortRef = useRef<AbortController | null>(null);

  // Secondary drawer & proposals state
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<WarRoomDrawerTab>("briefs");
  const [proposals, setProposals] = useState<AgentProposalItem[]>([]);
  const [resolvedProposalIds, setResolvedProposalIds] = useState<Record<string, "ACCEPT" | "REJECT">>({});
  const [ledger, setLedger] = useState<AgentLedgerScorecard | null>(null);
  const [memories, setMemories] = useState<AgentEpisodicMemory[]>([]);
  const [profile, setProfile] = useState<UserTradingProfile | null>(null);
  const [savingProfile, setSavingProfile] = useState(false);
  const [kolMode, setKolMode] = useState(urlMode === "kol");

  useEffect(() => {
    if (urlSymbol) setFocusedSymbol(urlSymbol);
  }, [urlSymbol]);

  useEffect(() => {
    setKolMode(urlMode === "kol");
  }, [urlMode]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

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
        title: "加载情报作战室失败",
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
      // keep existing state cleanly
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
      .getFeed({ category: feedCat, limit: 35 })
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

  // Fetch stock verdict when focusedSymbol is locked to a stock outside current pick list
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

  const handleSendMessage = useCallback(
    async (overrideText?: string, overrideSymbol?: string) => {
      if (!authUser) {
        redirectToLogin("登录后即可与交易参谋实时对话、自动核验并一键入池");
        return;
      }
      const text = (overrideText ?? chatInput).trim();
      if (!text || streaming) return;

      const targetSym = (overrideSymbol !== undefined ? overrideSymbol : focusedSymbol).trim();
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;

      const userTurn: WarRoomChatTurn = { id: `u_${Date.now()}`, role: "user", text };
      const advId = `a_${Date.now() + 1}`;
      setTurns((prev) => [
        ...prev,
        userTurn,
        {
          id: advId,
          role: "advisor",
          text: "",
          isStreaming: true,
          statusLabel: "正在连接参谋并校验今日盘面水位...",
          tools: [],
          personas: [],
          picks: [],
          proposals: [],
        },
      ]);
      if (overrideText === undefined) setChatInput("");
      setStreaming(true);

      try {
        await tradingAgentApi.streamAdvisorChat(
          {
            message: text,
            session_id: sessionId,
            symbol: targetSym || undefined,
            deep_consult: deepConsult,
          },
          accessToken,
          (pkt) => {
            if (pkt.event === "status") {
              const lbl = String(pkt.data.label ?? "");
              setTurns((prev) =>
                prev.map((t) => (t.id === advId ? { ...t, statusLabel: lbl } : t))
              );
            } else if (pkt.event === "gate") {
              if (pkt.data.session_id) setSessionId(String(pkt.data.session_id));
              const resolved = String(pkt.data.resolved_symbol ?? "");
              if (resolved && !focusedSymbol) {
                setFocusedSymbol(resolved);
              }
            } else if (pkt.event === "tool_result") {
              const tr = {
                tool: String(pkt.data.tool ?? ""),
                label: String(pkt.data.label ?? ""),
                ok: Boolean(pkt.data.ok ?? true),
              };
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId ? { ...t, tools: [...(t.tools ?? []), tr] } : t
                )
              );
            } else if (pkt.event === "persona_view") {
              const pv = pkt.data as unknown as PersonaViewCard;
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId ? { ...t, personas: [...(t.personas ?? []), pv] } : t
                )
              );
            } else if (pkt.event === "picks") {
              const pks = (pkt.data.picks as AgentPickItem[]) ?? [];
              const cats = (pkt.data.catalysts as AgentCatalystItem[]) ?? [];
              if (pks.length > 0) {
                setChatPicks(pks);
                setFocusedSymbol(pks[0].symbol);
                setFocusedName(pks[0].name);
              }
              if (cats.length > 0) setChatCatalysts(cats);
              setTurns((prev) =>
                prev.map((t) => (t.id === advId ? { ...t, picks: pks } : t))
              );
            } else if (pkt.event === "delta") {
              const chunk = String(pkt.data.text ?? "");
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId
                    ? { ...t, text: t.text + chunk, statusLabel: "正在实时输出会诊结论..." }
                    : t
                )
              );
            } else if (pkt.event === "proposal") {
              const prop = pkt.data as unknown as AgentProposalItem;
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId
                    ? { ...t, proposals: [...(t.proposals ?? []), prop] }
                    : t
                )
              );
              setProposals((prev) => [
                prop,
                ...prev.filter((x) => x.proposal_id !== prop.proposal_id),
              ]);
            } else if (pkt.event === "done") {
              const engine = String(pkt.data.engine_mode ?? "");
              setTurns((prev) =>
                prev.map((t) =>
                  t.id === advId ? { ...t, isStreaming: false, engineMode: engine } : t
                )
              );
            }
          },
          ctrl.signal
        );
      } catch (err) {
        if ((err as Error).name === "AbortError") {
          setTurns((prev) =>
            prev.map((t) =>
              t.id === advId ? { ...t, isStreaming: false, stopped: true } : t
            )
          );
        } else {
          const msg = err instanceof Error ? err.message : "连接参谋失败，请稍后重试";
          setTurns((prev) =>
            prev.map((t) =>
              t.id === advId
                ? { ...t, isStreaming: false, text: t.text || `对话中断：${msg}` }
                : t
            )
          );
          pushToast({ title: "参谋对话请求失败", description: msg, tone: "danger" });
        }
      } finally {
        setTurns((prev) =>
          prev.map((t) => (t.id === advId ? { ...t, isStreaming: false } : t))
        );
        setStreaming(false);
      }
    },
    [authUser, redirectToLogin, chatInput, streaming, focusedSymbol, sessionId, deepConsult, accessToken, pushToast]
  );

  const handlePickAction = async (
    pick: AgentPickItem,
    action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST" | "DISMISS"
  ) => {
    if (!authUser) {
      redirectToLogin("登录后可一键加入明日作战池或自选分组");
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
      if (action === "DISMISS") void loadBundle();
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
      redirectToLogin("登录后可一键加入明日作战池");
      return;
    }
    try {
      const updated = await api.addResearchPool(accessToken, [symbol], "情报作战室");
      setResearchPool(updated);
      pushToast({ title: `已将 ${shortCode(symbol)} 加入明日作战池`, tone: "success" });
    } catch (err) {
      pushToast({ title: "加入作战池失败", description: String(err), tone: "danger" });
    }
  };

  const handleDirectAddWatchlist = async (symbol: string) => {
    if (!authUser || !accessToken) {
      redirectToLogin("登录后可一键加入「AI精选」自选");
      return;
    }
    try {
      const wl = await api.addWatchlist(accessToken, symbol, "AI精选");
      setWatchlist(wl.groups, wl.items);
      pushToast({ title: `已将 ${shortCode(symbol)} 加入「AI精选」自选`, tone: "success" });
    } catch (err) {
      pushToast({ title: "加入自选失败", description: String(err), tone: "danger" });
    }
  };

  const handleResolveProposal = async (proposalId: string, decision: "ACCEPT" | "REJECT") => {
    if (!authUser) {
      redirectToLogin("登录后可审批并写回作战提案");
      return;
    }
    try {
      await tradingAgentApi.resolveProposal(proposalId, { decision }, accessToken);
      setProposals((prev) => prev.filter((p) => p.proposal_id !== proposalId));
      setResolvedProposalIds((prev) => ({ ...prev, [proposalId]: decision }));
      pushToast({
        title: decision === "ACCEPT" ? "已一键采纳并写回系统" : "已忽略该提案",
        tone: decision === "ACCEPT" ? "success" : "info",
      });
    } catch (err) {
      pushToast({
        title: "审批提案失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    }
  };

  const handleSaveProfile = async () => {
    if (!authUser || !profile) {
      redirectToLogin("登录后可保存个人风控与自动同步规则");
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

  const gate = bundle?.market_gate;
  const isRiskTight = gate ? !gate.allow_new_buy || gate.position_cap_pct <= 30 : false;

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-canvas">
      {/* Slim Plain-Chinese Regime Bar + Toolbox Triggers */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-3 py-1.5 text-[11px]">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {gate ? (
            <>
              <span
                className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 font-semibold ${
                  isRiskTight
                    ? "border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn"
                    : "border-up/40 bg-up/15 text-up"
                }`}
              >
                {isRiskTight ? (
                  <ShieldAlert className="h-3 w-3" />
                ) : (
                  <ShieldCheck className="h-3 w-3" />
                )}
                今日情绪：{gate.emotion_stage} · {gate.index_regime}
              </span>
              <span className="font-mono-num rounded border border-hairline bg-subtle px-2 py-0.5 text-ink1">
                建议总仓 <strong>≤{gate.position_cap_pct}%</strong> · 单票 ≤{gate.single_pos_cap_pct}%
              </span>
              <span
                className="hidden max-w-[420px] truncate text-ink2 xl:inline"
                title={gate.arbitration_decision}
              >
                {gate.arbitration_decision}
              </span>
            </>
          ) : (
            <span className="text-ink2">正在读取今日情绪周期与仓位水位...</span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => {
              setDrawerTab("briefs");
              setDrawerOpen(true);
            }}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic"
          >
            <Clock className="h-3 w-3 text-optic" />
            每日简报
          </button>
          <button
            type="button"
            onClick={() => {
              setDrawerTab("ledger");
              setDrawerOpen(true);
            }}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic"
          >
            <Trophy className="h-3 w-3 text-gold" />
            战绩复盘
          </button>
          <button
            type="button"
            onClick={() => setKolMode((prev) => !prev)}
            className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-semibold ${
              kolMode
                ? "border-gold/60 bg-gold/15 text-gold"
                : "border-hairline bg-subtle text-ink1 hover:border-optic"
            }`}
          >
            <Award className="h-3 w-3 text-gold" />
            选手胜率榜
          </button>
          <button
            type="button"
            onClick={() => {
              setDrawerTab("profile");
              setDrawerOpen(true);
            }}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic"
          >
            <Sliders className="h-3 w-3 text-ink2" />
            风控同步
            {profile?.auto_sync_enabled && (
              <span className="h-1.5 w-1.5 rounded-full bg-optic" title="S级自动同步已开启" />
            )}
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => {
              void loadBundle();
              void loadSideData();
            }}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>
        </div>
      </div>

      {/* Unified 3-Column Locked Viewport or KOL Leaderboard */}
      {kolMode ? (
        <div className="min-h-0 flex-1 overflow-hidden">
          <KolLeaderboardPanel onBack={() => setKolMode(false)} />
        </div>
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-1 overflow-hidden lg:grid-cols-12">
        <WarRoomLeadsPane
          picks={mergedPicks}
          feedItems={feedItems}
          feedCat={feedCat}
          loading={loading}
          selectedSymbol={selectedPick?.symbol || focusedSymbol}
          onChangeFeedCat={setFeedCat}
          onSelectPick={(p) => {
            setFocusedSymbol(p.symbol);
            setFocusedName(p.name);
          }}
          onAskAboutPick={(p) => {
            setFocusedSymbol(p.symbol);
            setFocusedName(p.name);
            void handleSendMessage(
              `全面会诊 ${p.name}(${shortCode(p.symbol)})：当前位置适合低吸吗？止损位与明日竞价观察要点是什么？`,
              p.symbol
            );
          }}
          onAskAboutCatalyst={(item) => {
            setFocusedSymbol("");
            setFocusedName("");
            void handleSendMessage(
              `结合这条催化线索，帮我筛出受益核心标的并给出低吸与止损位：「${item.title.slice(0, 60)}」`,
              ""
            );
          }}
        />

        <WarRoomChatPane
          authenticated={Boolean(authUser)}
          focusedSymbol={focusedSymbol}
          focusedName={focusedName || selectedPick?.name || ""}
          deepConsult={deepConsult}
          streaming={streaming}
          turns={turns}
          chatInput={chatInput}
          resolvedProposalIds={resolvedProposalIds}
          onChangeFocusedSymbol={(sym) => {
            setFocusedSymbol(sym);
            setFocusedName("");
          }}
          onClearFocusedSymbol={() => {
            setFocusedSymbol("");
            setFocusedName("");
          }}
          onToggleDeepConsult={setDeepConsult}
          onChangeChatInput={setChatInput}
          onSendMessage={(txt, sym) => void handleSendMessage(txt, sym)}
          onStopStreaming={() => abortRef.current?.abort()}
          onClearTurns={() => {
            setTurns([]);
            setSessionId(null);
          }}
          onRequireLogin={() =>
            redirectToLogin("登录后即可与交易参谋实时对话、自动核验并一键入池")
          }
          onSelectPick={(p) => {
            setFocusedSymbol(p.symbol);
            setFocusedName(p.name);
          }}
          onPickAction={(p, act) => void handlePickAction(p, act)}
          onResolveProposal={(pid, dec) => void handleResolveProposal(pid, dec)}
          onCopyText={(txt) => {
            void navigator.clipboard
              .writeText(txt)
              .then(() => pushToast({ title: "已复制参谋结论", tone: "success" }))
              .catch(() => pushToast({ title: "复制失败，请手动选中", tone: "warn" }));
          }}
        />

        <WarRoomConclusionPane
          selectedPick={selectedPick}
          selectedCatalyst={selectedCatalyst}
          stockVerdict={stockVerdict}
          focusedSymbol={focusedSymbol}
          focusedName={focusedName}
          pendingProposals={proposals}
          actingKey={actingKey}
          onPickAction={(p, act) => void handlePickAction(p, act)}
          onDirectAddPool={(sym) => void handleDirectAddPool(sym)}
          onDirectAddWatchlist={(sym) => void handleDirectAddWatchlist(sym)}
          onJumpWatchChart={(sym) => {
            selectStock(sym);
            setActiveView("watch");
          }}
          onAskFocusedStock={(sym, nm) => {
            setFocusedSymbol(sym);
            setFocusedName(nm);
            void handleSendMessage(
              `请详细分析 ${nm || shortCode(sym)} 的均线筹码、龙虎榜与拥挤度，并帮我生成明日低吸计划与止损提醒提案`,
              sym
            );
          }}
          onResolveProposal={(pid, dec) => void handleResolveProposal(pid, dec)}
        />
        </div>
      )}

      <WarRoomDrawerModal
        open={drawerOpen}
        activeTab={drawerTab}
        briefs={bundle?.briefs ?? []}
        ledger={ledger}
        memories={memories}
        profile={profile}
        savingProfile={savingProfile}
        onOpenChange={setDrawerOpen}
        onChangeTab={setDrawerTab}
        onChangeProfile={setProfile}
        onSaveProfile={() => void handleSaveProfile()}
      />
    </div>
  );
}
