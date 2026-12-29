"use client";

import { readable } from "@/components/advisor/advisorTypes";
import { AdvisorHabitEditor } from "@/components/advisor/AdvisorHabitEditor";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import * as Dialog from "@/components/shared/ControlledDialog";
import { BookOpen, Scale, ShieldCheck, Sliders, Trophy, X } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { AgentEpisodicMemory, AgentLedgerScorecard } from "@/types/tradingAgent";
import {
  formatActionVerdictLabel,
  formatMemoryLessonTypeLabel,
  formatMemoryScopeLabel,
  shortCode,
} from "./warRoomFormat";
import { AdvisorProfile } from "./AdvisorProfile";
import { AdvisorInbox } from "./AdvisorInbox";
import type { AdvisorInboxState } from "./useResearchActions";

export type WarRoomDrawerTab = "proposals" | "ledger" | "memories" | "profile";

interface WarRoomDrawerModalProps {
  open: boolean;
  activeTab: WarRoomDrawerTab;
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
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-overlay-drawer fixed right-3 top-3 bottom-3 z-50 flex w-[min(560px,calc(100vw-24px))] flex-col overflow-hidden rounded-card bg-rail shadow-2xl outline-none max-sm:inset-0 max-sm:w-full max-sm:rounded-none max-sm:pb-[env(safe-area-inset-bottom)]"
        >
          <div className="flex items-center justify-between bg-panel px-4 pt-3">
            <Dialog.Title className="text-sm font-bold text-ink1">研判与记录</Dialog.Title>
            <Dialog.Close
              aria-label="关闭研判与记录"
              className="rounded-subtle bg-subtle p-2 text-ink2 hover:bg-subtle hover:text-ink1"
            >
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          {/* Drawer Tabs */}
          <div className="grid shrink-0 grid-cols-4 items-center gap-1 bg-panel px-3 py-2 text-xs">
            {[
              {
                id: "proposals" as const,
                label: "建议记录",
                icon: ShieldCheck,
              },
              { id: "ledger" as const, label: "战绩复盘", icon: Trophy },
              { id: "memories" as const, label: "习惯记忆", icon: BookOpen },
              { id: "profile" as const, label: "风控同步", icon: Sliders },
            ].map((t) => {
              const Icon = t.icon;
              return (
                <button
                  key={t.id}
                  type="button"
                  disabled={!open}
                  aria-pressed={activeTab === t.id}
                  onClick={() => { if (open) onChangeTab(t.id); }}
                  className={`inline-flex min-h-9 items-center justify-center gap-1 rounded-subtle px-1 py-1 font-semibold transition-colors ${
                    activeTab === t.id ? "bg-optic/15 text-optic" : "text-ink2 hover:bg-subtle hover:text-ink1"
                  }`}
                >
                  <Icon className="hidden h-3.5 w-3.5 sm:inline" />
                  {t.label}
                </button>
              );
            })}
          </div>

          <div key={activeTab} className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-3 text-xs sm:p-4">
            {activeTab === "proposals" && <AdvisorInbox data={inbox} />}
            {(activeTab === "ledger" || activeTab === "memories") && ledgerError && (
              <div role="alert" className="mb-3 rounded-subtle bg-gold/10 p-3 text-gold">
                部分记录未能更新。
                <button className="desk-button" type="button" onClick={() => void inbox.refresh()}>
                  重新读取
                </button>
              </div>
            )}
            {activeTab === "ledger" && (
              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-3 rounded-subtle bg-subtle px-4 py-3 sm:grid-cols-4">
                  {[
                    ["次日达标率", ledger?.attack_win_rate_pct, ledger?.attack_count, false],
                    ["风险命中率", ledger?.veto_avoidance_rate_pct, ledger?.veto_count, false],
                    ["次日平均涨跌", ledger?.avg_t1_return_pct, ledger?.attack_count, true],
                    ["三日平均涨跌", ledger?.avg_t3_return_pct, ledger?.t3_count, true],
                  ].map(([title, value, n, signed]) => (
                    <div key={String(title)}>
                      <div className="text-[11px] text-ink2">{title}</div>
                      <span className="font-mono-num text-base font-semibold text-ink1">
                        {typeof value === "number" && Number.isFinite(value)
                          ? fmtPct(value, signed ? 2 : 1, !!signed)
                          : "—"}
                      </span>
                      <span className="font-mono-num block text-[10px] text-ink2">{n ?? 0} 条</span>
                    </div>
                  ))}
                </div>
                <details className="text-xs leading-relaxed text-ink2">
                  <summary className="cursor-pointer text-optic">查看判定标准</summary>
                  <p className="pt-2">
                    取最近 {ledger?.total_decisions ?? 0} 条判断，其中 {ledger?.settled_count ?? 0}{" "}
                    条已有次日行情。次日最高涨幅达 3% 或收涨至少 1.5% 记为达标。风险提示后次日炸板或收跌至少 4.5%
                    记为命中。
                  </p>
                  <p>
                    平均涨跌只统计观察条件符合的股票，相对记录时的参考价计算。停牌或资料缺失时不顺延，结果仅用于核对判断。
                  </p>
                </details>
                <div className="space-y-1.5">
                  <div className="font-semibold text-ink1">近期判断与后续表现</div>
                  {(ledger?.items ?? []).length === 0 ? (
                    <div className="rounded-subtle border border-hairline bg-panel p-4 text-center text-ink2">
                      尚无可核对的判断，记录后可在这里查看次日和第三个交易日的表现。
                    </div>
                  ) : (
                    ledger!.items.slice(0, 12).map((item) => (
                      <div key={item.decision_id} className="rounded-subtle bg-panel px-3 py-2.5 text-xs">
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-ink1">
                            {item.name} <span className="font-mono-num text-ink2">{shortCode(item.symbol)}</span>
                          </span>
                          <span className="font-mono-num text-[10px] text-ink2">
                            {item.scope === "USER" ? "个人" : "系统"} · {item.trade_date}
                          </span>
                        </div>
                        <div className="mt-1 flex items-center justify-between text-[11px]">
                          <span className="text-optic">{formatActionVerdictLabel(item.action_verdict)}</span>
                          <span className="font-mono-num text-ink1">
                            {item.t1_close_pct !== null ? `次日 ${fmtPct(item.t1_close_pct)}` : "次日行情待补"}
                            {item.t3_close_pct != null && " · 三日 " + fmtPct(item.t3_close_pct)}
                          </span>
                        </div>
                        {item.audit_note && <div className="mt-1 text-[11px] text-ink2">{item.audit_note}</div>}
                      </div>
                    ))
                  )}
                </div>
              </div>
            )}
            {activeTab === "memories" && (
              <div className="space-y-3">
                {authenticated && !hidden && <AdvisorHabitEditor />}
                <div className="space-y-1.5 border-t border-hairline pt-3">
                  <div className="flex items-center gap-1.5 font-semibold text-ink1">
                    <BookOpen className="h-3.5 w-3.5 text-optic" />
                    个人习惯与历史复盘
                  </div>
                  <div className="rounded-subtle border border-optic/30 bg-optic/5 p-2 text-[11px] text-ink2">
                    <Scale className="mr-1 inline h-3 w-3 text-optic" />
                    启用的个人习惯仅供本人提问时使用，可随时停用或删除。
                  </div>
                  {hidden ? (
                    <p>隐私遮挡中，已隐藏记忆。</p>
                  ) : memories.length === 0 ? (
                    <div className="rounded-subtle border border-hairline bg-panel p-4 text-center text-ink2">
                      还没有可复核的案例，待次日收盘核对实际变化。
                    </div>
                  ) : (
                    memories.map((m) => {
                      const canEditMem =
                        Boolean(onUpdateMemory) && authenticated && (m.scope !== "PLATFORM" || isAdmin);
                      return (
                        <div
                          key={m.memory_id}
                          className={`rounded-subtle border border-hairline bg-panel p-2.5 text-[11px] transition-opacity ${
                            m.is_active ? "" : "opacity-60"
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <div className="font-semibold text-ink1">{readable(m.title)}</div>
                              <div className="mt-1 flex flex-wrap items-center gap-1 text-[10px]">
                                <span className="rounded-subtle bg-optic/10 px-1.5 py-0.5 font-medium text-optic">
                                  {formatMemoryLessonTypeLabel(m.lesson_type)}
                                </span>
                                <span className="rounded-subtle bg-subtle px-1.5 py-0.5 text-ink2">
                                  {formatMemoryScopeLabel(m.scope)}
                                </span>
                                <span className="rounded-subtle bg-subtle px-1.5 py-0.5 text-ink2">
                                  {readable(m.emotion_stage) || "全周期"}
                                </span>
                              </div>
                            </div>
                            <div className="flex shrink-0 items-center gap-1">
                              {canEditMem ? (
                                <>
                                  <PrecisionSelect
                                    aria-label="错题权重"
                                    size="xs"
                                    disabled={!open}
                                    value={Number(m.weight ?? 1)}
                                    onChange={(weight) => { if (open) onUpdateMemory?.(m.memory_id, { weight }); }}
                                    options={Array.from(
                                      new Set([0.5, 1, 1.1, 1.15, 1.3, 1.6, Number(m.weight ?? 1)])
                                    )
                                      .sort((a, b) => a - b)
                                      .map((w) => [w, "权重 " + w] as const)}
                                  />
                                  <button
                                    type="button"
                                    disabled={!open}
                                    onClick={() => { if (open) onUpdateMemory?.(m.memory_id, { is_active: !m.is_active }); }}
                                    className={`rounded-subtle border px-1.5 py-0.5 text-[10px] font-semibold ${
                                      m.is_active
                                        ? "border-up/45 bg-up/15 text-up"
                                        : "border-hairline bg-subtle text-ink2"
                                    }`}
                                  >
                                    {m.is_active ? "启用中" : "已停用"}
                                  </button>
                                </>
                              ) : (
                                <span className="font-mono-num rounded-subtle bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                                  {m.is_active ? `权重 ${m.weight}` : "已停用"}
                                </span>
                              )}
                            </div>
                          </div>
                          <p className="mt-1.5 break-words leading-relaxed text-ink2">{readable(m.lesson_text)}</p>
                          <div className="flex items-center justify-between gap-2">
                            <time className="font-mono-num text-ink2">{m.trade_date}</time>
                            {m.scope === "USER" && authenticated && <AdvisorHabitEditor removeId={m.memory_id} />}
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            )}

            {activeTab === "profile" && <AdvisorProfile />}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
