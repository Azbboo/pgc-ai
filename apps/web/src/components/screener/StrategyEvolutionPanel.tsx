"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ArrowRight,
  Bot,
  CheckCircle2,
  FlaskConical,
  GitBranch,
  History,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Trophy,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type {
  EmotionStageKey,
  StrategyEvolutionPayload,
  StrategyHistoryItem,
  StrategyId,
  StrategyPerformancePayload,
} from "@/types/terminal";
import { EmotionStrategyMatrix } from "./EmotionStrategyMatrix";
import { StrategyEquityChart } from "./StrategyEquityChart";

interface StrategyEvolutionPanelProps {
  initialFocusStrategy?: StrategyId | null;
  onEvolutionChanged?: () => void;
}

function fmtOptPct(val: number | null | undefined) {
  if (val === null || val === undefined || !Number.isFinite(val)) return "待次日";
  return fmtPct(val);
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
    if (runningEvo) return;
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

  const pendingProposals = (evo?.proposals ?? []).filter((p) => p.status === "PROPOSED");
  const resolvedProposals = (evo?.proposals ?? []).filter((p) => p.status !== "PROPOSED");

  return (
    <div className="flex-1 space-y-3 overflow-y-auto p-3 text-xs">
      {/* Top Executive Agent Reflection Strip */}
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
                    windowDays === d ? "bg-optic text-slate-950 font-bold" : "text-ink2 hover:text-ink1"
                  }`}
                >
                  近{d}日
                </button>
              ))}
            </div>
            <button
              type="button"
              disabled={runningEvo}
              onClick={handleRunEvolution}
              className="flex items-center gap-1 rounded-md bg-gold px-2.5 py-1 text-[11px] font-bold text-slate-950 hover:opacity-90 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${runningEvo ? "animate-spin" : ""}`} />
              {runningEvo ? "验真进化中..." : "立即同步验真与进化"}
            </button>
          </div>
        </div>
      </section>

      {loading && !perf ? (
        <div className="py-16 text-center text-xs text-ink2">
          正在核算 6 大策略 T+1 / T+3 / T+5 实盘表现与 100 万模拟仓净值...
        </div>
      ) : (
        <>
          {/* 1. Dual-Track Equity Race Chart + 6-Strategy Leaderboard */}
          {perf && (
            <div className="grid grid-cols-1 gap-3 xl:grid-cols-12">
              <div className="xl:col-span-7">
                <StrategyEquityChart
                  data={perf}
                  opticTheme={opticTheme}
                  focusedStrategyId={focusedStrategy === "ALL" ? null : focusedStrategy}
                />
              </div>

              {/* Compact 6-Strategy Dual-Track Leaderboard */}
              <div className="flex flex-col panel-card p-3 xl:col-span-5">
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
                        onClick={() =>
                          setFocusedStrategy(active ? "ALL" : row.strategy_id)
                        }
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
                            <span>胜率 <b className="text-ink1">{row.win_rate.toFixed(1)}%</b></span>
                            <span>给肉 <b className="text-gold">{row.meat_rate.toFixed(0)}%</b></span>
                            <span>次日均 <b className={pctTone(row.avg_close_pct)}>{fmtPct(row.avg_close_pct)}</b></span>
                            <span>大面 <b className={row.big_noodle_rate >= 22 ? "text-down" : "text-ink1"}>{row.big_noodle_rate.toFixed(0)}%</b></span>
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

          {/* 2. 6x6 Emotion x Strategy Win-Rate Heatmap */}
          {perf && (
            <EmotionStrategyMatrix
              data={perf}
              activeStrategyFilter={focusedStrategy}
              activeStageFilter={stageFilter}
              onSelectCell={handleMatrixSelect}
            />
          )}

          {/* 3. Agent Evolution Lab: Proposals (v1 -> v2 A/B Verification) + Shadow Pool + Version Tree */}
          {evo && (
            <section className="panel-card p-3">
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-gold" />
                  <span className="font-bold text-ink1">
                    AI 选股进化实验室（历史 A/B 实测提案 · 影子赛马 · 一键升级/回滚）
                  </span>
                  {pendingProposals.length > 0 && (
                    <span className="font-mono-num rounded bg-up/15 px-1.5 py-0.5 text-[10px] font-bold text-up">
                      {pendingProposals.length} 项待审提案
                    </span>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => setShowVersionTree((v) => !v)}
                  className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] text-ink1 hover:border-optic"
                >
                  <GitBranch className="h-3 w-3 text-optic" />
                  {showVersionTree ? "收起版本进化树" : `查看策略版本进化树 (${evo.version_tree.length})`}
                </button>
              </div>

              {/* Optional Expandable Version Evolution Tree with 1-Click Rollback */}
              {showVersionTree && (
                <div className="mb-3 rounded-lg border border-hairline bg-rail p-2.5">
                  <div className="mb-1.5 text-[11px] font-bold text-ink1">
                    策略版本进化树（支持随时一键切换或回滚至任意历史版本）
                  </div>
                  <div className="grid grid-cols-1 gap-1.5 md:grid-cols-2 xl:grid-cols-3">
                    {evo.version_tree.map((v) => {
                      const summ = v.summary as Record<string, number>;
                      return (
                        <div
                          key={v.version_id}
                          className="flex items-center justify-between gap-2 rounded border border-hairline bg-panel px-2.5 py-1.5 text-[10.5px]"
                        >
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className="font-bold text-ink1">{v.strategy_name}</span>
                              <span className="font-mono-num font-semibold text-optic">{v.version_tag}</span>
                              <span
                                className={`rounded px-1 py-0.5 text-[9px] font-bold ${
                                  v.status === "ACTIVE"
                                    ? "bg-up/15 text-up"
                                    : v.status === "SHADOW"
                                    ? "bg-purpleWarn/15 text-purpleWarn"
                                    : "bg-subtle text-ink2"
                                }`}
                              >
                                {v.status === "ACTIVE" ? "当前生效" : v.status === "SHADOW" ? "影子跟测" : "已归档"}
                              </span>
                            </div>
                            <div className="mt-0.5 truncate text-[10px] text-ink2">{v.change_note}</div>
                            {Number.isFinite(summ?.portfolio_return_pct) && (
                              <div className="font-mono-num text-[9.5px] text-ink2">
                                模拟 {fmtPct(summ.portfolio_return_pct)} · 胜率 {Number(summ.win_rate ?? 0).toFixed(1)}%
                              </div>
                            )}
                          </div>
                          {v.status !== "ACTIVE" && (
                            <button
                              type="button"
                              disabled={actingId === v.version_id}
                              onClick={() => handleRollback(v.version_id)}
                              className="flex shrink-0 items-center gap-0.5 rounded border border-optic/50 bg-optic/10 px-2 py-1 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                            >
                              <RotateCcw className="h-3 w-3" />
                              启用/回滚
                            </button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Pending Proposals Grid */}
              {pendingProposals.length === 0 ? (
                <div className="rounded-lg border border-dashed border-hairline bg-subtle/30 py-6 text-center text-[11px] text-ink2">
                  当前所有进化提案已处理完毕，可点击上方「立即同步验真与进化」重新扫描最新行情归因。
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-2.5 xl:grid-cols-2">
                  {pendingProposals.map((prop) => {
                    const bm = prop.baseline_metrics;
                    const pm = prop.proposed_metrics;
                    const dWin = pm.win_rate - bm.win_rate;
                    const dAvg = pm.avg_close_pct - bm.avg_close_pct;
                    const dNoodle = pm.big_noodle_rate - bm.big_noodle_rate;
                    const dEq = pm.portfolio_return_pct - bm.portfolio_return_pct;
                    const busy = actingId === prop.proposal_id;
                    return (
                      <div
                        key={prop.proposal_id}
                        className="flex flex-col justify-between rounded-lg border border-gold/40 bg-rail/90 p-3"
                      >
                        <div>
                          {/* Header */}
                          <div className="flex flex-wrap items-center justify-between gap-1.5">
                            <div className="flex items-center gap-1.5">
                              <span className="rounded bg-gold/20 px-1.5 py-0.5 text-[10px] font-bold text-gold">
                                {prop.strategy_name}
                              </span>
                              <span className="font-mono-num flex items-center gap-1 text-[10px] text-optic">
                                {prop.base_version_id.split("@")[1]?.slice(0, 6) || "v1.0"}
                                <ArrowRight className="h-3 w-3" />
                                <b>{prop.proposed_version_tag}</b>
                              </span>
                            </div>
                            <span className="rounded bg-subtle px-1.5 py-0.5 text-[9.5px] text-ink2">
                              {prop.engine_mode}
                            </span>
                          </div>

                          <div className="mt-1.5 text-xs font-bold text-ink1">{prop.title}</div>
                          <p className="mt-1 whitespace-pre-line text-[11px] leading-relaxed text-ink2">
                            {prop.diagnosis_text}
                          </p>

                          {/* Rule Diff Pills */}
                          <div className="mt-2 space-y-1 rounded border border-hairline bg-panel p-2 text-[10.5px]">
                            <div className="text-[10px] font-semibold text-ink2">规则优化变动对比：</div>
                            {prop.diff_items.map((df, i) => (
                              <div key={i} className="flex flex-wrap items-center gap-1.5">
                                <span className="font-semibold text-ink1">{df.field}：</span>
                                <span className="line-through opacity-65 text-ink2">{df.old}</span>
                                <ArrowRight className="h-2.5 w-2.5 text-gold" />
                                <span className="font-semibold text-gold">{df.new}</span>
                              </div>
                            ))}
                          </div>

                          {/* Old vs New Historical A/B Backtest Grid */}
                          <div className="font-mono-num mt-2 grid grid-cols-4 gap-1.5 rounded border border-hairline bg-app p-2 text-center text-[10px]">
                            <div>
                              <div className="text-ink2">次日胜率</div>
                              <div className="font-bold text-ink1">{pm.win_rate.toFixed(1)}%</div>
                              <div className={dWin >= 0 ? "text-up" : "text-down"}>
                                {dWin >= 0 ? "+" : ""}
                                {dWin.toFixed(1)}%
                              </div>
                            </div>
                            <div>
                              <div className="text-ink2">次日均益</div>
                              <div className={`font-bold ${pctTone(pm.avg_close_pct)}`}>
                                {fmtPct(pm.avg_close_pct)}
                              </div>
                              <div className={dAvg >= 0 ? "text-up" : "text-down"}>
                                {dAvg >= 0 ? "+" : ""}
                                {dAvg.toFixed(2)}%
                              </div>
                            </div>
                            <div>
                              <div className="text-ink2">大面率</div>
                              <div className="font-bold text-ink1">{pm.big_noodle_rate.toFixed(1)}%</div>
                              <div className={dNoodle <= 0 ? "text-up" : "text-down"}>
                                {dNoodle >= 0 ? "+" : ""}
                                {dNoodle.toFixed(1)}%
                              </div>
                            </div>
                            <div>
                              <div className="text-ink2">模拟仓收益</div>
                              <div className={`font-bold ${pctTone(pm.portfolio_return_pct)}`}>
                                {fmtPct(pm.portfolio_return_pct)}
                              </div>
                              <div className={dEq >= 0 ? "text-up" : "text-down"}>
                                {dEq >= 0 ? "+" : ""}
                                {dEq.toFixed(2)}%
                              </div>
                            </div>
                          </div>
                        </div>

                        {/* Human-in-the-loop Action Row */}
                        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-1.5 border-t border-hairline pt-2">
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleProposalAction(prop.proposal_id, "adopt")}
                              className="flex items-center gap-1 rounded bg-up px-2.5 py-1 text-[11px] font-bold text-white hover:opacity-90 disabled:opacity-40"
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              一键升级为主策略
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleProposalAction(prop.proposal_id, "shadow")}
                              className="flex items-center gap-1 rounded border border-purpleWarn/60 bg-purpleWarn/15 px-2.5 py-1 text-[11px] font-semibold text-purpleWarn hover:bg-purpleWarn hover:text-slate-950 disabled:opacity-40"
                            >
                              <FlaskConical className="h-3.5 w-3.5" />
                              放入影子池跟测
                            </button>
                          </div>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleProposalAction(prop.proposal_id, "dismiss")}
                            className="flex items-center gap-0.5 rounded px-2 py-1 text-[10.5px] text-ink2 hover:bg-subtle hover:text-ink1"
                          >
                            <X className="h-3 w-3" />
                            暂不采用
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {/* Recently Resolved Proposals compact strip */}
              {resolvedProposals.length > 0 && (
                <div className="mt-2.5 flex flex-wrap items-center gap-1.5 border-t border-hairline pt-2 text-[10px] text-ink2">
                  <span className="font-semibold">近期进化记录：</span>
                  {resolvedProposals.slice(0, 6).map((rp) => (
                    <span
                      key={rp.proposal_id}
                      className="rounded border border-hairline bg-subtle px-1.5 py-0.5"
                    >
                      {rp.strategy_name} {rp.proposed_version_tag} ·{" "}
                      <b
                        className={
                          rp.status === "ADOPTED"
                            ? "text-up"
                            : rp.status === "SHADOW"
                            ? "text-purpleWarn"
                            : "text-ink2"
                        }
                      >
                        {rp.status === "ADOPTED" ? "已升级" : rp.status === "SHADOW" ? "影子跟测中" : "已忽略"}
                      </b>
                    </span>
                  ))}
                </div>
              )}
            </section>
          )}

          {/* 4. Historical Daily Pick Real Next-Day / T+3 / T+5 Outcome Ledger */}
          <section className="panel-card p-3">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="flex items-center gap-1.5 font-bold text-ink1">
                  <History className="h-3.5 w-3.5 text-optic" />
                  每日选股次日 / 多日真实兑现账单
                </span>
                {focusedStrategy !== "ALL" && (
                  <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
                    已筛策略：{perf?.leaderboard.find((x) => x.strategy_id === focusedStrategy)?.short_name || focusedStrategy}
                  </span>
                )}
                {stageFilter !== "ALL" && (
                  <span className="rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold">
                    情绪：{perf?.emotion_stages.find((s) => s.key === stageFilter)?.label || stageFilter}
                  </span>
                )}
                {(focusedStrategy !== "ALL" || stageFilter !== "ALL") && (
                  <button
                    type="button"
                    onClick={() => {
                      setFocusedStrategy("ALL");
                      setStageFilter("ALL");
                    }}
                    className="text-[10px] text-ink2 hover:text-optic"
                  >
                    清除筛选
                  </button>
                )}
              </div>

              <div className="flex items-center gap-1 rounded bg-subtle p-0.5 text-[10.5px]">
                {[
                  { id: "ALL" as const, label: "全部记录" },
                  { id: "BIG_MEAT" as const, label: "吃大肉(≥3%)" },
                  { id: "WIN" as const, label: "次日收红" },
                  { id: "NOODLE" as const, label: "吃面复盘" },
                ].map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setOutcomeFilter(f.id)}
                    className={`rounded px-2 py-0.5 font-medium ${
                      outcomeFilter === f.id ? "bg-panel text-ink1 font-semibold" : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="max-h-72 overflow-auto rounded border border-hairline">
              <table className="w-full min-w-[760px] text-left text-[11px]">
                <thead className="sticky top-0 border-b border-hairline bg-subtle text-[10px] text-ink2">
                  <tr>
                    <th className="px-2.5 py-1.5 font-medium">入选日 / 情绪</th>
                    <th className="px-2.5 py-1.5 font-medium">策略 / 等级</th>
                    <th className="px-2.5 py-1.5 font-medium">标的 / 入选价</th>
                    <th className="px-2.5 py-1.5 text-right font-medium">次日开盘</th>
                    <th className="px-2.5 py-1.5 text-right font-medium">次日冲高</th>
                    <th className="px-2.5 py-1.5 text-right font-medium">次日收盘</th>
                    <th className="px-2.5 py-1.5 text-right font-medium">3日收盘</th>
                    <th className="px-2.5 py-1.5 text-right font-medium">5日收盘</th>
                    <th className="px-2.5 py-1.5 font-medium">入选简评</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline">
                  {history.length === 0 ? (
                    <tr>
                      <td colSpan={9} className="py-8 text-center text-ink2">
                        当前筛选条件下暂无选股历史记录。
                      </td>
                    </tr>
                  ) : (
                    history.map((it) => {
                      const histQueue = {
                        title: "选股历史验真队列",
                        items: history.map((x) => ({
                          symbol: x.symbol,
                          name: x.name,
                          tag: `${x.trade_date.slice(5)} ${x.strategy_name}`,
                        })),
                      };
                      return (
                        <tr
                          key={`${it.trade_date}-${it.strategy_id}-${it.symbol}`}
                          onContextMenu={(e) => {
                            e.preventDefault();
                            openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: it.symbol, name: it.name });
                          }}
                          className="hover:bg-subtle/60"
                        >
                          <td className="font-mono-num whitespace-nowrap px-2.5 py-1.5">
                            <span className="text-ink1">{it.trade_date.slice(5)}</span>
                            <span className="ml-1 rounded bg-subtle px-1 py-0.5 text-[9.5px] text-ink2">
                              {it.emotion_label}
                            </span>
                          </td>
                          <td className="whitespace-nowrap px-2.5 py-1.5">
                            <span className="font-semibold text-ink1">{it.strategy_name}</span>
                            <span className="ml-1 rounded bg-gold/15 px-1 text-[9.5px] font-bold text-gold">
                              {it.grade}
                            </span>
                          </td>
                          <td className="whitespace-nowrap px-2.5 py-1.5">
                            <button
                              type="button"
                              onClick={() => selectStock(it.symbol, true, histQueue)}
                              className="font-bold text-ink1 hover:text-optic"
                            >
                              {it.name}
                            </button>
                            <span className="font-mono-num ml-1 text-[10px] text-ink2">
                              {fmtPrice(it.entry_close)}
                            </span>
                            {it.is_big_noodle && (
                              <ShieldAlert className="ml-1 inline h-3 w-3 text-down" />
                            )}
                          </td>
                          <td className={`font-mono-num px-2.5 py-1.5 text-right ${pctTone(it.next_open_pct)}`}>
                            {fmtOptPct(it.next_open_pct)}
                          </td>
                          <td className={`font-mono-num px-2.5 py-1.5 text-right font-semibold ${pctTone(it.next_high_pct)}`}>
                            {fmtOptPct(it.next_high_pct)}
                          </td>
                          <td className={`font-mono-num px-2.5 py-1.5 text-right font-bold ${pctTone(it.next_close_pct)}`}>
                            {fmtOptPct(it.next_close_pct)}
                          </td>
                          <td className={`font-mono-num px-2.5 py-1.5 text-right ${pctTone(it.t3_close_pct)}`}>
                            {fmtOptPct(it.t3_close_pct)}
                          </td>
                          <td className={`font-mono-num px-2.5 py-1.5 text-right ${pctTone(it.t5_close_pct)}`}>
                            {fmtOptPct(it.t5_close_pct)}
                          </td>
                          <td className="max-w-[220px] truncate px-2.5 py-1.5 text-[10.5px] text-ink2" title={it.reason_brief}>
                            {it.reason_brief}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
