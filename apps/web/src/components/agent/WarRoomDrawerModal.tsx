"use client";

import { useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import {
  BookOpen,
  Clock,
  Scale,
  ShieldCheck,
  Sliders,
  Trophy,
  X,
} from "lucide-react";
import { AgentLesson } from "@/components/research/library/Lesson";
import { fmtPct } from "@/lib/formatters";
import type {
  AgentDailyBriefItem,
  AgentEpisodicMemory,
  AgentLedgerScorecard,
} from "@/types/tradingAgent";
import {
  formatActionVerdictLabel,
  formatBriefSlotLabel,
  formatMemoryLessonTypeLabel,
  formatMemoryScopeLabel,
  FormattedWarRoomText,
  shortCode,
} from "./warRoomFormat";
import { AdvisorProfile } from "./AdvisorProfile";
import { AdvisorInbox } from "./AdvisorInbox";
import type { AdvisorInboxState } from "./useResearchActions";

export type WarRoomDrawerTab = "briefs" | "proposals" | "ledger" | "profile";

interface WarRoomDrawerModalProps {
  open: boolean;
  activeTab: WarRoomDrawerTab;
  briefs: AgentDailyBriefItem[];
  inbox: AdvisorInboxState;
  ledgerError: boolean;
  ledger: AgentLedgerScorecard | null;
  memories: AgentEpisodicMemory[];
  isAdmin?: boolean;
  authenticated?: boolean;
  onOpenChange: (open: boolean) => void;
  onChangeTab: (tab: WarRoomDrawerTab) => void;
  onUpdateMemory?: (memoryId: string, patch: { is_active?: boolean; weight?: number }) => void;
}

export function WarRoomDrawerModal({
  open,
  activeTab,
  briefs,
  inbox,
  ledgerError,
  ledger,
  memories,
  isAdmin = false,
  authenticated = false,
  onOpenChange,
  onChangeTab,
  onUpdateMemory,
}: WarRoomDrawerModalProps) {
  const [selectedBriefId, setSelectedBriefId] = useState("");
  const activeBrief =
    briefs.find((b) => b.brief_id === selectedBriefId) ?? briefs[0] ?? null;

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-pop-in fixed right-3 top-3 bottom-3 z-50 flex w-[min(560px,calc(100vw-24px))] flex-col overflow-hidden rounded-3xl bg-rail shadow-2xl outline-none max-sm:inset-0 max-sm:w-full max-sm:rounded-none max-sm:pb-[env(safe-area-inset-bottom)]"
        >
          <div className="flex items-center justify-between bg-panel px-4 pt-3">
            <Dialog.Title className="text-sm font-bold text-ink1">
              研判与记录
            </Dialog.Title>
            <Dialog.Close aria-label="关闭研判与记录" className="rounded-xl bg-subtle p-2 text-ink2 hover:bg-subtle hover:text-ink1">
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          {/* Drawer Tabs */}
          <div className="grid shrink-0 grid-cols-4 items-center gap-1 bg-panel px-3 py-2 text-xs">
            {[
              { id: "briefs" as const, label: "每日简报", icon: Clock },
              {
                id: "proposals" as const,
                label: "建议记录",
                icon: ShieldCheck,
              },
              { id: "ledger" as const, label: "战绩复盘", icon: Trophy },
              { id: "profile" as const, label: "风控同步", icon: Sliders },
            ].map((t) => {
              const Icon = t.icon;
              return (
                <button
                  key={t.id}
                  type="button"
                  aria-pressed={activeTab===t.id}
                  onClick={() => onChangeTab(t.id)}
                  className={`inline-flex min-h-9 items-center justify-center gap-1 rounded-xl px-1 py-1 font-semibold transition-colors ${
                    activeTab === t.id
                      ? "bg-optic/15 text-optic"
                      : "text-ink2 hover:bg-subtle hover:text-ink1"
                  }`}
                >
                  <Icon className="hidden h-3.5 w-3.5 sm:inline" />
                  {t.label}
                </button>
              );
            })}
          </div>

          <div key={activeTab} className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-3 text-xs sm:p-4">
            {activeTab === "briefs" && (
              <div className="space-y-3">
                {briefs.length === 0 ? (
                  <div className="rounded-xl border border-hairline bg-panel p-5 text-center text-ink2">
                    今日暂未生成盘前/盘后简报，开盘前与收盘后会自动更新。
                  </div>
                ) : (
                  <>
                    <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                      {briefs.slice(0, 6).map((b) => (
                        <button
                          key={b.brief_id}
                          type="button"
                          onClick={() => setSelectedBriefId(b.brief_id)}
                          className={`rounded-lg border p-2.5 text-left transition-colors ${
                            activeBrief?.brief_id === b.brief_id
                              ? "border-optic bg-panel shadow-sm"
                              : "border-hairline bg-panel/70 hover:border-optic/50"
                          }`}
                        >
                          <div className="flex items-center justify-between text-[10px]">
                            <span className="font-semibold text-optic">
                              {formatBriefSlotLabel(b.slot_kind)}
                            </span>
                            <span className="font-mono-num text-ink2">{b.trade_date}</span>
                          </div>
                          <div className="mt-0.5 line-clamp-1 font-semibold text-ink1">
                            {b.title}
                          </div>
                        </button>
                      ))}
                    </div>

                    {activeBrief && (
                      <div className="rounded-xl border border-hairline bg-panel p-3.5">
                        <div className="mb-2 text-xs font-bold text-ink1">{activeBrief.title}</div>
                        <FormattedWarRoomText text={activeBrief.summary_md} />
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            {activeTab === "proposals" && <AdvisorInbox data={inbox}/>}
            {activeTab === "ledger" && ledgerError && <div role="alert" className="mb-3 rounded-2xl bg-gold/10 p-3 text-gold">
              部分记录未能更新。<button className="desk-button" type="button" onClick={()=>void inbox.refresh()}>重新读取</button>
            </div>}
            {activeTab === "ledger" && (
              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-3 rounded-2xl bg-subtle px-4 py-3 sm:grid-cols-4">
                  {[
                    ["次日达标率",ledger?.attack_win_rate_pct,ledger?.attack_count,false],
                    ["风险命中率",ledger?.veto_avoidance_rate_pct,ledger?.veto_count,false],
                    ["次日平均涨跌",ledger?.avg_t1_return_pct,ledger?.attack_count,true],
                    ["三日平均涨跌",ledger?.avg_t3_return_pct,ledger?.t3_count,true],
                  ].map(([title,value,n,signed])=><div key={String(title)}>
                    <div className="text-[11px] text-ink2">{title}</div>
                    <span className="font-mono-num text-base font-semibold text-ink1">
                      {typeof value==="number" && Number.isFinite(value) ? fmtPct(value, signed?2:1,!!signed) : "—"}
                    </span>
                    <span className="font-mono-num block text-[10px] text-ink2">{n ?? 0} 条</span>
                  </div>)}
                </div>
                <details className="text-xs leading-relaxed text-ink2">
                  <summary className="cursor-pointer text-optic">查看判定标准</summary>
                  <p className="pt-2">取最近 {ledger?.total_decisions ?? 0} 条判断，其中 {ledger?.settled_count ?? 0} 条已有次日行情。次日最高涨幅达 3% 或收涨至少 1.5% 记为达标。风险提示后次日炸板或收跌至少 4.5% 记为命中。</p>
                  <p>平均涨跌只统计观察条件符合的股票，相对记录时的参考价计算。停牌或资料缺失时不顺延，结果仅用于核对判断。</p>
                </details>
                <div className="space-y-1.5">
                  <div className="font-semibold text-ink1">近期判断与后续表现</div>
                  {(ledger?.items ?? []).length === 0 ? (
                    <div className="rounded-lg border border-hairline bg-panel p-4 text-center text-ink2">
                      尚无可核对的判断，记录后可在这里查看次日和第三个交易日的表现。
                    </div>
                  ) : (
                    ledger!.items.slice(0, 12).map((item) => (
                      <div
                        key={item.decision_id}
                        className="rounded-xl bg-panel px-3 py-2.5 text-xs"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-ink1">
                            {item.name}{" "}
                            <span className="font-mono-num text-ink2">
                              {shortCode(item.symbol)}
                            </span>
                          </span>
                          <span className="font-mono-num text-[10px] text-ink2">
                            {item.scope==="USER" ? "个人" : "系统"} · {item.trade_date}
                          </span>
                        </div>
                        <div className="mt-1 flex items-center justify-between text-[10.5px]">
                          <span className="text-optic">
                            {formatActionVerdictLabel(item.action_verdict)}
                          </span>
                          <span className="font-mono-num text-ink1">
                            {item.t1_close_pct !== null
                              ? `次日 ${fmtPct(item.t1_close_pct)}`
                                : "次日行情待补"}
                            {item.t3_close_pct != null && " · 三日 "+fmtPct(item.t3_close_pct)}
                          </span>
                        </div>
                        {item.audit_note && (
                          <div className="mt-1 text-[10.5px] text-ink2">{item.audit_note}</div>
                        )}
                      </div>
                    ))
                  )}
                </div>

                <div className="space-y-1.5 border-t border-hairline pt-3">
                  <div className="flex items-center gap-1.5 font-semibold text-ink1">
                    <BookOpen className="h-3.5 w-3.5 text-optic" />
                    历史复盘错题本
                  </div>
                  <div className="rounded-lg border border-optic/30 bg-optic/5 p-2 text-[10.5px] text-ink2">
                    <Scale className="mr-1 inline h-3 w-3 text-optic" />
                    公开与个人案例分开记录。需要复用时，可整理为待核实的个人记忆。
                  </div>
                  {memories.length === 0 ? (
                    <div className="rounded-lg border border-hairline bg-panel p-4 text-center text-ink2">
                      还没有可复核的案例，待次日收盘核对实际变化。
                    </div>
                  ) : (
                    memories.map((m) => {
                      const canEditMem =
                        Boolean(onUpdateMemory) &&
                        authenticated &&
                        (m.scope !== "PLATFORM" || isAdmin);
                      return (
                        <div
                          key={m.memory_id}
                          className={`rounded-xl border border-hairline bg-panel p-2.5 text-[11px] transition-opacity ${
                            m.is_active ? "" : "opacity-60"
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <div className="font-semibold text-ink1">{m.title}</div>
                              <div className="mt-1 flex flex-wrap items-center gap-1 text-[10px]">
                                <span className="rounded bg-optic/10 px-1.5 py-0.5 font-medium text-optic">
                                  {formatMemoryLessonTypeLabel(m.lesson_type)}
                                </span>
                                <span className="rounded bg-subtle px-1.5 py-0.5 text-ink2">
                                  {formatMemoryScopeLabel(m.scope)}
                                </span>
                                <span className="rounded bg-subtle px-1.5 py-0.5 text-ink2">
                                  {m.emotion_stage || "全周期"}
                                </span>
                              </div>
                            </div>
                            <div className="flex shrink-0 items-center gap-1">
                              {canEditMem ? (
                                <>
                                  <select
                                    aria-label="错题权重"
                                    value={String(m.weight ?? 1)}
                                    onChange={(e) =>
                                      onUpdateMemory?.(m.memory_id, {
                                        weight: Number(e.target.value),
                                      })
                                    }
                                    className="font-mono-num rounded border border-hairline bg-subtle px-1 py-0.5 text-[10px] text-ink1"
                                  >
                                    {Array.from(
                                      new Set([0.5, 1, 1.1, 1.15, 1.3, 1.6, Number(m.weight ?? 1)])
                                    )
                                      .sort((a, b) => a - b)
                                      .map((w) => (
                                        <option key={w} value={String(w)}>
                                          权重 {w}
                                        </option>
                                      ))}
                                  </select>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      onUpdateMemory?.(m.memory_id, { is_active: !m.is_active })
                                    }
                                    className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
                                      m.is_active
                                        ? "border-up/45 bg-up/15 text-up"
                                        : "border-hairline bg-subtle text-ink2"
                                    }`}
                                  >
                                    {m.is_active ? "启用中" : "已停用"}
                                  </button>
                                </>
                              ) : (
                                <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                                  {m.is_active ? `权重 ${m.weight}` : "已停用"}
                                </span>
                              )}
                            </div>
                          </div>
                          <p className="mt-1.5 break-words leading-relaxed text-ink2">{m.lesson_text}</p>
                          <div className="flex items-center justify-between gap-2">
                            <time className="font-mono-num text-ink2">{m.trade_date}</time>
                            {m.is_active&&authenticated&&<AgentLesson item={m}/>}
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            )}

            {activeTab === "profile" && <AdvisorProfile/>}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
