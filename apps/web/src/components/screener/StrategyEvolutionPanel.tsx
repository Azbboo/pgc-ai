"use client";

import { useCallback, useEffect, useState } from "react";
import { Bot, RefreshCw, Trophy } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  EmotionStageKey,
  StrategyEvolutionPayload,
  StrategyHistoryItem,
  StrategyId,
  StrategyPerformancePayload,
} from "@/types/terminal";
import { EmotionStrategyMatrix } from "./EmotionStrategyMatrix";
import { StrategyEquityChart } from "./StrategyEquityChart";
import { StrategyEvolutionLabSection } from "./StrategyEvolutionLabSection";
import { StrategyHistoryTable } from "./StrategyHistoryTable";

interface StrategyEvolutionPanelProps {
  initialFocusStrategy?: StrategyId | null;
  onEvolutionChanged?: () => void;
}

function pctTone(val: number | null | undefined) {
  if (val === null || val === undefined || !Number.isFinite(val)) return "text-ink2";
  if (val > 0) return "text-up";
  if (val < 0) return "text-down";
  return "text-ink1";
}

export function StrategyEvolutionPanel({
  initialFocusStrategy,
  onEvolutionChanged,
}: StrategyEvolutionPanelProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const isAdmin = authUser?.role === "admin";

  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [windowDays, setWindowDays] = useState(45);
  const [focusedStrategy, setFocusedStrategy] = useState<string>(initialFocusStrategy || "ALL");
  const [stageFilter, setStageFilter] = useState<string>("ALL");
  const [outcomeFilter, setOutcomeFilter] = useState<"ALL" | "WIN" | "BIG_MEAT" | "NOODLE">("ALL");
  const [showVersionTree, setShowVersionTree] = useState(false);

  const [perf, setPerf] = useState<StrategyPerformancePayload | null>(null);
  const [evo, setEvo] = useState<StrategyEvolutionPayload | null>(null);
  const [history, setHistory] = useState<StrategyHistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [runningEvo, setRunningEvo] = useState(false);
  const [actingId, setActingId] = useState<string | null>(null);

  useEffect(() => {
    if (initialFocusStrategy) {
      setFocusedStrategy(initialFocusStrategy);
    }
  }, [initialFocusStrategy]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [pRes, eRes, hRes] = await Promise.all([
        api.strategyPerformance(windowDays),
        api.strategyEvolution(),
        api.strategyHistory({
          strategy_id: focusedStrategy,
          stage_key: stageFilter,
          outcome_filter: outcomeFilter,
          days: windowDays,
          limit: 120,
        }),
      ]);
      setPerf(pRes);
      setEvo(eRes);
      setHistory(hRes.items);
    } catch {
      // ignore transient errors
    } finally {
      setLoading(false);
    }
  }, [windowDays, focusedStrategy, stageFilter, outcomeFilter]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleRunEvolution = async () => {
    if (!isAdmin || runningEvo) return;
    setRunningEvo(true);
    try {
      const res = await api.runStrategyEvolution(
        {
          days: windowDays,
          force_rescan: false,
          hydrate_remote: true,
        },
        accessToken
      );
      setEvo(res.evolution);
      await loadAll();
      onEvolutionChanged?.();
      pushToast({
        title: "选股次日验真与 AI 进化复盘已完成",
        description: `已刷新 ${res.evolution.history_days} 日历史账本，生成 ${res.evolution.pending_count} 项可验证进化提案`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "验真进化失败", description: String(err), tone: "danger" });
    } finally {
      setRunningEvo(false);
    }
  };

  const handleProposalAction = async (proposalId: string, action: "adopt" | "shadow" | "dismiss") => {
    if (!isAdmin) return;
    setActingId(proposalId);
    try {
      const res = await api.actOnEvolutionProposal(proposalId, action, accessToken);
      setEvo(res.evolution);
      await loadAll();
      onEvolutionChanged?.();
      pushToast({ title: res.message, tone: action === "dismiss" ? "info" : "success" });
    } catch (err) {
      pushToast({ title: "操作失败", description: String(err), tone: "danger" });
    } finally {
      setActingId(null);
    }
  };

  const handleRollback = async (versionId: string) => {
    if (!isAdmin) return;
    setActingId(versionId);
    try {
      const res = await api.rollbackStrategyVersion(versionId, accessToken);
      setEvo(res.evolution);
      await loadAll();
      onEvolutionChanged?.();
      pushToast({ title: res.message, tone: "success" });
    } catch (err) {
      pushToast({ title: "切换版本失败", description: String(err), tone: "danger" });
    } finally {
      setActingId(null);
    }
  };

  const handleMatrixSelect = (sid: StrategyId, sk: EmotionStageKey) => {
    if (focusedStrategy === sid && stageFilter === sk) {
      setFocusedStrategy("ALL");
      setStageFilter("ALL");
    } else {
      setFocusedStrategy(sid);
      setStageFilter(sk);
    }
  };

  return (
    <div className="flex-1 space-y-3 overflow-y-auto p-3 text-xs">
      <section className="rounded-lg border border-optic/35 bg-gradient-to-r from-optic/10 via-panel to-gold/10 p-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="flex items-center gap-1.5 text-xs font-bold text-ink1">
                <Bot className="h-4 w-4 text-optic" />
                选股自进化助手 · 每日实盘验真与归因简报
              </span>
              {evo?.latest_trade_date && (
                <span className="font-mono-num rounded bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
                  最新验真日 {evo.latest_trade_date} · 近 {evo.history_days} 个交易日
                </span>
              )}
              <span className="rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold">
                每日 15:25 自动复盘进化
              </span>
            </div>
            <p className="mt-1.5 leading-relaxed text-[11.5px] text-ink1">
              {evo?.overall_brief || "正在汇总近周期 6 大策略次日表现与 100 万纪律模拟仓净值..."}
            </p>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-1.5">
            <div className="flex items-center gap-0.5 rounded-md border border-hairline bg-panel p-0.5 text-[10.5px]">
              {[20, 45, 60].map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => setWindowDays(d)}
                  className={`font-mono-num rounded px-2 py-0.5 font-medium ${
                    windowDays === d ? "bg-optic font-bold text-slate-950" : "text-ink2 hover:text-ink1"
                  }`}
                >
                  近{d}日
                </button>
              ))}
            </div>
            {isAdmin ? (
              <button
                type="button"
                disabled={runningEvo}
                onClick={handleRunEvolution}
                className="flex items-center gap-1 rounded-md bg-gold px-2.5 py-1 text-[11px] font-bold text-slate-950 hover:opacity-90 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${runningEvo ? "animate-spin" : ""}`} />
                {runningEvo ? "验真进化中..." : "立即同步验真与进化"}
              </button>
            ) : (
              <span className="rounded border border-hairline bg-panel px-2 py-1 text-[10.5px] text-ink2">
                只读观测 · 调度仅限管理员
              </span>
            )}
          </div>
        </div>
      </section>

      {loading && !perf ? (
        <div className="py-16 text-center text-xs text-ink2">
          正在核算 6 大策略 T+1 / T+3 / T+5 实盘表现与 100 万模拟仓净值...
        </div>
      ) : (
        <>
          {perf && (
            <div className="grid grid-cols-1 gap-3 xl:grid-cols-12">
              <div className="xl:col-span-7">
                <StrategyEquityChart
                  data={perf}
                  opticTheme={opticTheme}
                  focusedStrategyId={focusedStrategy === "ALL" ? null : focusedStrategy}
                />
              </div>

              <div className="panel-card flex flex-col p-3 xl:col-span-5">
                <div className="mb-2 flex items-center justify-between">
                  <span className="flex items-center gap-1.5 font-bold text-ink1">
                    <Trophy className="h-3.5 w-3.5 text-gold" />
                    6大策略双轨战绩排行（点行联动左图）
                  </span>
                  {focusedStrategy !== "ALL" && (
                    <button
                      type="button"
                      onClick={() => {
                        setFocusedStrategy("ALL");
                        setStageFilter("ALL");
                      }}
                      className="text-[10px] text-optic hover:underline"
                    >
                      查看全部
                    </button>
                  )}
                </div>

                <div className="flex-1 space-y-1.5 overflow-y-auto">
                  {perf.leaderboard.map((row, idx) => {
                    const active = focusedStrategy === row.strategy_id;
                    return (
                      <button
                        key={row.version_id}
                        type="button"
                        onClick={() => setFocusedStrategy(active ? "ALL" : row.strategy_id)}
                        className={`flex w-full items-center justify-between gap-2 rounded-md border px-2.5 py-2 text-left transition-colors ${
                          active
                            ? "border-optic/70 bg-optic/10"
                            : "border-hairline bg-subtle/40 hover:border-optic/40"
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span
                              className={`font-mono-num flex h-4 w-4 shrink-0 items-center justify-center rounded text-[9.5px] font-bold ${
                                idx === 0
                                  ? "bg-up/20 text-up"
                                  : idx === 1
                                  ? "bg-gold/20 text-gold"
                                  : "bg-subtle text-ink2"
                              }`}
                            >
                              {idx + 1}
                            </span>
                            <span className="truncate font-bold text-ink1">{row.strategy_name}</span>
                            <span className="font-mono-num rounded bg-panel px-1 py-0.5 text-[9px] text-ink2">
                              {row.version_tag}
                            </span>
                            {row.status === "SHADOW" && (
                              <span className="rounded bg-purpleWarn/20 px-1 py-0.5 text-[9px] font-semibold text-purpleWarn">
                                影子赛马
                              </span>
                            )}
                          </div>
                          <div className="font-mono-num mt-1 flex flex-wrap items-center gap-2 text-[10px] text-ink2">
                            <span>
                              胜率 <b className="text-ink1">{row.win_rate.toFixed(1)}%</b>
                            </span>
                            <span>
                              给肉 <b className="text-gold">{row.meat_rate.toFixed(0)}%</b>
                            </span>
                            <span>
                              次日均 <b className={pctTone(row.avg_close_pct)}>{fmtPct(row.avg_close_pct)}</b>
                            </span>
                            <span>
                              大面{" "}
                              <b className={row.big_noodle_rate >= 22 ? "text-down" : "text-ink1"}>
                                {row.big_noodle_rate.toFixed(0)}%
                              </b>
                            </span>
                          </div>
                        </div>

                        <div className="font-mono-num shrink-0 text-right">
                          <div className={`text-xs font-bold ${pctTone(row.portfolio_return_pct)}`}>
                            {fmtPct(row.portfolio_return_pct)}
                          </div>
                          <div className="text-[9.5px] text-ink2">
                            {row.portfolio_final_wan.toFixed(1)}万 · 撤{row.portfolio_max_dd_pct.toFixed(1)}%
                          </div>
                          {row.saved_dd_pct > 0.3 && (
                            <div className="text-[9px] text-gold">控仓少撤 {row.saved_dd_pct.toFixed(1)}%</div>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          )}

          {perf && (
            <EmotionStrategyMatrix
              data={perf}
              activeStrategyFilter={focusedStrategy}
              activeStageFilter={stageFilter}
              onSelectCell={handleMatrixSelect}
            />
          )}

          {evo && (
            <StrategyEvolutionLabSection
              evo={evo}
              isAdmin={isAdmin}
              showVersionTree={showVersionTree}
              actingId={actingId}
              onToggleVersionTree={() => setShowVersionTree((v) => !v)}
              onProposalAction={handleProposalAction}
              onRollback={handleRollback}
            />
          )}

          <StrategyHistoryTable
            history={history}
            perf={perf}
            focusedStrategy={focusedStrategy}
            stageFilter={stageFilter}
            outcomeFilter={outcomeFilter}
            onChangeOutcomeFilter={setOutcomeFilter}
            onClearFilters={() => {
              setFocusedStrategy("ALL");
              setStageFilter("ALL");
            }}
            onSelectStock={selectStock}
            onContextMenu={openStockContextMenu}
          />
        </>
      )}
    </div>
  );
}
