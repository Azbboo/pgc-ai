"use client";

import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  BookOpen,
  Check,
  Clock,
  Scale,
  ShieldCheck,
  Sliders,
  Sparkles,
  Trophy,
  X,
} from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type {
  AgentCapitalTier,
  AgentDailyBriefItem,
  AgentEpisodicMemory,
  AgentLedgerScorecard,
  AgentProposalItem,
  UserTradingProfile,
} from "@/types/tradingAgent";
import { formatBriefSlotLabel, FormattedWarRoomText, shortCode } from "./warRoomFormat";

export type WarRoomDrawerTab = "briefs" | "proposals" | "ledger" | "profile";

interface WarRoomDrawerModalProps {
  open: boolean;
  activeTab: WarRoomDrawerTab;
  briefs: AgentDailyBriefItem[];
  proposals: AgentProposalItem[];
  ledger: AgentLedgerScorecard | null;
  memories: AgentEpisodicMemory[];
  profile: UserTradingProfile | null;
  savingProfile: boolean;
  onOpenChange: (open: boolean) => void;
  onChangeTab: (tab: WarRoomDrawerTab) => void;
  onChangeProfile: (next: UserTradingProfile) => void;
  onSaveProfile: () => void;
  onResolveProposal: (proposalId: string, decision: "ACCEPT" | "REJECT") => void;
}

export function WarRoomDrawerModal({
  open,
  activeTab,
  briefs,
  proposals,
  ledger,
  memories,
  profile,
  savingProfile,
  onOpenChange,
  onChangeTab,
  onChangeProfile,
  onSaveProfile,
  onResolveProposal,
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
          className="glass-surface pgc-pop-in fixed right-3 top-3 bottom-3 z-50 flex w-[min(560px,calc(100vw-24px))] flex-col overflow-hidden rounded-2xl border border-line-strong bg-rail shadow-2xl outline-none"
        >
          <div className="flex items-center justify-between border-b border-hairline bg-panel px-4 py-3">
            <Dialog.Title className="text-sm font-bold text-ink1">
              作战室工具箱
            </Dialog.Title>
            <Dialog.Close className="rounded-md border border-hairline p-1 text-ink2 hover:bg-subtle hover:text-ink1">
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          {/* Drawer Tabs */}
          <div className="flex flex-wrap items-center gap-1 border-b border-hairline bg-panel/70 px-3 py-2 text-xs">
            {[
              { id: "briefs" as const, label: "每日简报", icon: Clock },
              {
                id: "proposals" as const,
                label: proposals.length > 0 ? `待确认 (${proposals.length})` : "待确认提案",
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
                  onClick={() => onChangeTab(t.id)}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-semibold transition-colors ${
                    activeTab === t.id
                      ? "bg-optic/15 text-optic"
                      : "text-ink2 hover:bg-subtle hover:text-ink1"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {t.label}
                </button>
              );
            })}
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto p-4 text-xs">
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

            {activeTab === "proposals" && (
              <div className="space-y-2.5">
                {proposals.length === 0 ? (
                  <div className="rounded-xl border border-hairline bg-panel p-5 text-center text-ink2">
                    暂无待确认作战提案。在「问参谋」对话中生成低吸或止损计划提案后，可在此集中审批写回。
                  </div>
                ) : (
                  proposals.map((prop) => (
                    <div
                      key={prop.proposal_id}
                      className="space-y-2 rounded-xl border border-gold/45 bg-panel p-3.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold text-ink1">{prop.title}</span>
                        <span className="font-mono-num rounded bg-gold/15 px-1.5 py-0.5 text-[10.5px] font-semibold text-gold">
                          {shortCode(prop.symbol)}
                        </span>
                      </div>
                      <p className="text-[11.5px] leading-relaxed text-ink2">{prop.rationale}</p>
                      <div className="flex items-center gap-2 pt-1">
                        <button
                          type="button"
                          onClick={() => onResolveProposal(prop.proposal_id, "ACCEPT")}
                          className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg bg-optic px-3 py-1.5 text-xs font-bold text-slate-950 hover:opacity-90"
                        >
                          <Check className="h-3.5 w-3.5" />
                          一键采纳写回
                        </button>
                        <button
                          type="button"
                          onClick={() => onResolveProposal(prop.proposal_id, "REJECT")}
                          className="inline-flex items-center justify-center gap-1 rounded-lg border border-hairline bg-subtle px-3 py-1.5 text-xs text-ink2 hover:text-ink1"
                        >
                          <X className="h-3.5 w-3.5" />
                          忽略
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}

            {activeTab === "ledger" && (
              <div className="space-y-4">
                <div className="font-mono-num grid grid-cols-3 gap-2">
                  <div className="rounded-xl border border-hairline bg-panel p-3">
                    <div className="text-[10.5px] text-ink2">进攻胜率</div>
                    <div className="mt-1 text-base font-bold text-up">
                      {ledger ? `${ledger.attack_win_rate_pct}%` : "--"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-hairline bg-panel p-3">
                    <div className="text-[10.5px] text-ink2">风控避坑率</div>
                    <div className="mt-1 text-base font-bold text-optic">
                      {ledger ? `${ledger.veto_avoidance_rate_pct}%` : "--"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-hairline bg-panel p-3">
                    <div className="text-[10.5px] text-ink2">次日均收益</div>
                    <div className="mt-1 text-base font-bold text-ink1">
                      {ledger ? fmtPct(ledger.avg_t1_return_pct) : "--"}
                    </div>
                  </div>
                </div>

                <div className="space-y-1.5">
                  <div className="font-semibold text-ink1">近期实盘验真记录</div>
                  {(ledger?.items ?? []).length === 0 ? (
                    <div className="rounded-lg border border-hairline bg-panel p-4 text-center text-ink2">
                      暂无已结算记录，收盘后将按真实行情自动统计胜率与避坑率。
                    </div>
                  ) : (
                    ledger!.items.slice(0, 12).map((item) => (
                      <div
                        key={item.decision_id}
                        className="rounded-lg border border-hairline bg-panel p-2.5 text-[11px]"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-ink1">
                            {item.name}{" "}
                            <span className="font-mono-num text-ink2">
                              {shortCode(item.symbol)}
                            </span>
                          </span>
                          <span className="font-mono-num text-[10px] text-ink2">
                            {item.trade_date}
                          </span>
                        </div>
                        <div className="mt-1 flex items-center justify-between text-[10.5px]">
                          <span className="text-optic">{item.action_verdict}</span>
                          <span className="font-mono-num text-ink1">
                            {item.t1_close_pct !== null
                              ? `次日 ${fmtPct(item.t1_close_pct)}`
                              : "待次日收盘验真"}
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
                    仅作为同周期前车之鉴提示，不会突破底层仓位与止损红线。
                  </div>
                  {memories.length === 0 ? (
                    <div className="rounded-lg border border-hairline bg-panel p-4 text-center text-ink2">
                      暂无复盘错题沉淀，大面或成功避坑案例结算后会自动记录。
                    </div>
                  ) : (
                    memories.map((m) => (
                      <div
                        key={m.memory_id}
                        className="rounded-xl border border-hairline bg-panel p-2.5 text-[11px]"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-ink1">{m.title}</span>
                          <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                            {m.emotion_stage || "全周期"}
                          </span>
                        </div>
                        <p className="mt-1 leading-relaxed text-ink2">{m.lesson_text}</p>
                      </div>
                    ))
                  )}
                </div>
              </div>
            )}

            {activeTab === "profile" && profile && (
              <div className="space-y-3.5 rounded-xl border border-hairline bg-panel p-4">
                <div>
                  <label className="mb-1 block text-[11px] font-semibold text-ink2">
                    资金体量档位（自动匹配选股容量与建议仓位）
                  </label>
                  <select
                    value={profile.capital_tier}
                    onChange={(e) =>
                      onChangeProfile({
                        ...profile,
                        capital_tier: e.target.value as AgentCapitalTier,
                      })
                    }
                    className="w-full rounded-lg border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1"
                  >
                    <option value="SMALL">小资金（10万~200万 · 聚焦高弹性前排核心）</option>
                    <option value="MID">中等资金（200万~2000万 · 分仓攻防平衡）</option>
                    <option value="LARGE">大资金（2000万+ · 偏重百亿容量趋势中军）</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-semibold text-ink2">
                    单票仓位上限：
                    <span className="font-mono-num text-optic">{profile.max_single_pos_pct}%</span>
                  </label>
                  <input
                    type="range"
                    min={10}
                    max={40}
                    step={5}
                    value={profile.max_single_pos_pct}
                    onChange={(e) =>
                      onChangeProfile({
                        ...profile,
                        max_single_pos_pct: Number(e.target.value),
                      })
                    }
                    className="w-full accent-optic"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-semibold text-ink2">
                    「AI精选」自选自动保留天数（1~7 日）
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={7}
                    value={profile.watchlist_retention_days}
                    onChange={(e) =>
                      onChangeProfile({
                        ...profile,
                        watchlist_retention_days: Math.max(1, Math.min(7, Number(e.target.value) || 3)),
                      })
                    }
                    className="font-mono-num w-24 rounded-lg border border-hairline bg-subtle px-2.5 py-1 text-xs text-ink1"
                  />
                </div>

                <div className="space-y-2 border-t border-hairline pt-3">
                  <label className="flex items-center gap-2 text-xs font-semibold text-ink1">
                    <input
                      type="checkbox"
                      checked={profile.auto_sync_enabled}
                      onChange={(e) =>
                        onChangeProfile({ ...profile, auto_sync_enabled: e.target.checked })
                      }
                      className="accent-optic"
                    />
                    开启盘后 S 级标的自动静默同步（不覆盖你的手动自选）
                  </label>
                  <label className="flex items-center gap-2 pl-5 text-xs text-ink2">
                    <input
                      type="checkbox"
                      disabled={!profile.auto_sync_enabled}
                      checked={profile.sync_watchlist}
                      onChange={(e) =>
                        onChangeProfile({ ...profile, sync_watchlist: e.target.checked })
                      }
                      className="accent-optic"
                    />
                    自动写入「AI精选」自选分组
                  </label>
                  <label className="flex items-center gap-2 pl-5 text-xs text-ink2">
                    <input
                      type="checkbox"
                      disabled={!profile.auto_sync_enabled}
                      checked={profile.sync_research_pool}
                      onChange={(e) =>
                        onChangeProfile({ ...profile, sync_research_pool: e.target.checked })
                      }
                      className="accent-optic"
                    />
                    自动写入选股作战池「AI待审」区
                  </label>
                  <label className="flex items-center gap-2 pl-5 text-xs text-ink2">
                    <input
                      type="checkbox"
                      disabled={!profile.auto_sync_enabled}
                      checked={profile.sync_review_plan}
                      onChange={(e) =>
                        onChangeProfile({ ...profile, sync_review_plan: e.target.checked })
                      }
                      className="accent-optic"
                    />
                    自动汇入盘后复盘明日备选
                  </label>
                </div>

                <button
                  type="button"
                  disabled={savingProfile}
                  onClick={onSaveProfile}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-optic px-3 py-2 text-xs font-bold text-slate-950 hover:opacity-90 disabled:opacity-50"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  {savingProfile ? "保存中..." : "保存个人风控与同步设置"}
                </button>
              </div>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
