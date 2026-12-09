"use client";

import { useEffect, useRef, useState } from "react";
import {
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  FolderPlus,
  Loader2,
  Lock,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  Star,
  X,
} from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { AgentPickItem, AgentProposalItem } from "@/types/tradingAgent";
import {
  FormattedWarRoomText,
  gradeCls,
  gradeTitle,
  shortCode,
  type WarRoomChatTurn,
} from "./warRoomFormat";

interface WarRoomChatPaneProps {
  authenticated: boolean;
  focusedSymbol: string;
  focusedName: string;
  deepConsult: boolean;
  streaming: boolean;
  turns: WarRoomChatTurn[];
  chatInput: string;
  resolvedProposalIds: Record<string, "ACCEPT" | "REJECT">;
  embeddedInDrawer?: boolean;
  onChangeFocusedSymbol: (symbol: string) => void;
  onClearFocusedSymbol: () => void;
  onToggleDeepConsult: (next: boolean) => void;
  onChangeChatInput: (val: string) => void;
  onSendMessage: (overrideText?: string, overrideSymbol?: string) => void;
  onStopStreaming: () => void;
  onClearTurns: () => void;
  onRequireLogin: () => void;
  onSelectPick: (pick: AgentPickItem) => void;
  onPickAction: (pick: AgentPickItem, action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST") => void;
  onResolveProposal: (proposalId: string, decision: "ACCEPT" | "REJECT") => void;
  onCopyText: (text: string) => void;
}

export function WarRoomChatPane({
  authenticated,
  focusedSymbol,
  focusedName,
  deepConsult,
  streaming,
  turns,
  chatInput,
  resolvedProposalIds,
  embeddedInDrawer = false,
  onChangeFocusedSymbol,
  onClearFocusedSymbol,
  onToggleDeepConsult,
  onChangeChatInput,
  onSendMessage,
  onStopStreaming,
  onClearTurns,
  onRequireLogin,
  onSelectPick,
  onPickAction,
  onResolveProposal,
  onCopyText,
}: WarRoomChatPaneProps) {
  const [symbolDraft, setSymbolDraft] = useState("");
  const [expandedEvidence, setExpandedEvidence] = useState<Record<string, boolean>>({});
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (distFromBottom < 180 || streaming) {
      el.scrollTop = el.scrollHeight;
    }
  }, [turns, streaming]);

  const focusLabel = focusedSymbol
    ? focusedName
      ? `${focusedName}(${shortCode(focusedSymbol)})`
      : shortCode(focusedSymbol)
    : "";

  const starterPrompts = focusedSymbol
    ? [
        `全面诊断 ${focusLabel}：现在适合低吸吗？止损和目标位设在哪？`,
        `核验 ${focusLabel} 龙虎榜与拥挤度，并帮我生成明日低吸计划提案`,
        `结合今天盘面情绪，帮我筛出 3 只低吸性价比最高的主线核心股`,
        `对照历史同周期复盘教训，提醒我明日早盘竞价最需要避开的坑`,
      ]
    : [
        "结合今天盘面催化，帮我筛出 3 只低吸性价比最高的主线核心股",
        "今天大盘情绪适合积极出手，还是应该管住手控仓防守？",
        "深挖「算力液冷与光模块」方向，挑出前排趋势中军并给低吸位",
        "对照历史同周期复盘教训，提醒我明日早盘竞价最需要避开的坑",
      ];

  const handleLockSymbolSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = symbolDraft.trim();
    if (!cleaned) return;
    onChangeFocusedSymbol(cleaned);
    setSymbolDraft("");
  };

  return (
    <section
      className={`flex min-h-0 flex-col bg-canvas ${
        embeddedInDrawer ? "flex-1" : "border-r border-hairline lg:col-span-5"
      }`}
    >
      {/* Focused Stock & Consultation Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-3 py-2 text-[11px]">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {!embeddedInDrawer && (
            <span className="inline-flex items-center gap-1.5 font-bold text-ink1">
              <Sparkles className="h-3.5 w-3.5 text-optic" />
              实时参谋对话
            </span>
          )}

          {focusedSymbol ? (
            <span className="inline-flex items-center gap-1 rounded-md border border-optic/45 bg-optic/12 px-2 py-0.5 text-[10.5px] font-semibold text-optic">
              焦点：{focusLabel}
              <button
                type="button"
                onClick={onClearFocusedSymbol}
                title="取消锁定个股，改为全市场视角"
                className="rounded hover:bg-optic/20"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ) : (
            <form onSubmit={handleLockSymbolSubmit} className="inline-flex items-center gap-1">
              <input
                type="text"
                value={symbolDraft}
                onChange={(e) => setSymbolDraft(e.target.value)}
                placeholder="锁定代码如 300502"
                className="font-mono-num w-32 rounded border border-hairline bg-subtle px-2 py-0.5 text-[10.5px] text-ink1 placeholder:text-ink2 focus:border-optic focus:outline-none"
              />
            </form>
          )}
        </div>

        <div className="flex items-center gap-2">
          <label
            title="开启后同时从多头进攻赔率与冷血风控排雷双视角深度拆解分歧"
            className="inline-flex cursor-pointer items-center gap-1 text-[10.5px] text-ink2 hover:text-ink1"
          >
            <input
              type="checkbox"
              checked={deepConsult}
              onChange={(e) => onToggleDeepConsult(e.target.checked)}
              className="accent-optic"
            />
            双视角研判
          </label>
          {turns.length > 0 && !streaming && (
            <button
              type="button"
              onClick={onClearTurns}
              title="清空对话重新开始"
              className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10.5px] text-ink2 hover:bg-subtle hover:text-ink1"
            >
              <RotateCcw className="h-3 w-3" />
              清空
            </button>
          )}
        </div>
      </div>

      {/* Scrollable Real-Time Conversation Stream */}
      <div ref={scrollRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 text-xs">
        {turns.length === 0 ? (
          <div className="space-y-3 rounded-xl border border-hairline bg-panel p-4">
            <div>
              <div className="text-xs font-bold text-ink1">
                直接发问：既能找今日核心股，也能诊个股买点与止损
              </div>
              <p className="mt-1 text-[11px] leading-relaxed text-ink2">
                点左侧任意精选股或催化快讯可直接带入深挖，或直接点击下方常用问题开始实时推演：
              </p>
            </div>
            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
              {starterPrompts.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  onClick={() => onSendMessage(preset)}
                  className="rounded-lg border border-hairline bg-subtle/70 p-2.5 text-left text-[11px] leading-snug text-ink1 transition-colors hover:border-optic/70 hover:bg-subtle"
                >
                  {preset}
                </button>
              ))}
            </div>
          </div>
        ) : (
          turns.map((turn) => {
            if (turn.role === "user") {
              return (
                <div key={turn.id} className="flex justify-end">
                  <div className="max-w-[85%] rounded-xl border border-optic/35 bg-optic/12 px-3 py-2 text-xs leading-relaxed text-ink1">
                    {turn.text}
                  </div>
                </div>
              );
            }

            const toolCount = turn.tools?.length ?? 0;
            const personaCount = turn.personas?.length ?? 0;
            const hasEvidence = toolCount > 0 || personaCount > 0;
            const isExpanded = Boolean(expandedEvidence[turn.id]);

            return (
              <div key={turn.id} className="space-y-2 rounded-xl border border-hairline bg-panel p-3">
                {/* Collapsible Top Evidence & Live Progress Bar */}
                {(turn.isStreaming || hasEvidence) && (
                  <div className="rounded-lg border border-hairline/80 bg-subtle/60">
                    <button
                      type="button"
                      disabled={!hasEvidence}
                      onClick={() =>
                        setExpandedEvidence((prev) => ({ ...prev, [turn.id]: !prev[turn.id] }))
                      }
                      className="flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-[10.5px] text-ink2 transition-colors hover:text-ink1 disabled:cursor-default"
                    >
                      <span className="flex min-w-0 items-center gap-1.5 truncate">
                        {turn.isStreaming ? (
                          <Loader2 className="h-3 w-3 shrink-0 animate-spin text-optic" />
                        ) : (
                          <CheckCircle2 className="h-3 w-3 shrink-0 text-down" />
                        )}
                        <span className="truncate font-medium text-ink1">
                          {turn.isStreaming
                            ? turn.statusLabel || "正在核验实时量价与盘面风控..."
                            : `已完成 ${toolCount} 项盘面核验${personaCount > 0 ? " · 多空双视角核验" : ""}`}
                        </span>
                      </span>
                      {hasEvidence && (
                        <span className="inline-flex shrink-0 items-center gap-0.5 text-[10px] text-optic">
                          {isExpanded ? "收起过程" : "展开过程"}
                          {isExpanded ? (
                            <ChevronUp className="h-3 w-3" />
                          ) : (
                            <ChevronDown className="h-3 w-3" />
                          )}
                        </span>
                      )}
                    </button>

                    {isExpanded && hasEvidence && (
                      <div className="space-y-2 border-t border-hairline/70 px-2.5 py-2">
                        {toolCount > 0 && (
                          <div className="flex flex-wrap gap-1">
                            {turn.tools!.map((tr, idx) => (
                              <span
                                key={idx}
                                className="rounded border border-hairline bg-panel px-1.5 py-0.5 text-[10px] text-ink2"
                              >
                                ✓ {tr.label}
                              </span>
                            ))}
                          </div>
                        )}
                        {personaCount > 0 && (
                          <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                            {turn.personas!.map((pv) => (
                              <div
                                key={pv.persona_id}
                                className="rounded-md border border-hairline bg-panel p-2 text-[10.5px]"
                              >
                                <div className="flex items-center justify-between gap-1">
                                  <span className="font-bold text-optic">{pv.display_name}</span>
                                  <span className="text-[10px] text-gold">{pv.stance}</span>
                                </div>
                                <p className="mt-1 leading-snug text-ink2">{pv.view}</p>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {/* Main Formatted Streaming Reply */}
                {turn.text ? (
                  <FormattedWarRoomText text={turn.text} streaming={Boolean(turn.isStreaming)} />
                ) : turn.isStreaming ? (
                  <div className="flex items-center gap-1.5 py-1 text-[11.5px] text-ink2">
                    <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-optic" />
                    正在结合实时行情与风控红线组织结论...
                  </div>
                ) : (
                  <div className="text-[11px] text-ink2">已中断本次生成。</div>
                )}

                {/* 4-Element Dual-Perspective Verdict Card */}
                {!turn.isStreaming && turn.verdictCard && (
                  <div className="grid grid-cols-1 gap-1.5 rounded-lg border border-hairline bg-subtle/45 p-2.5 text-[11px] sm:grid-cols-2">
                    <div>
                      <span className="font-semibold text-ink2">立场判定：</span>
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                          turn.verdictCard.stance === "做"
                            ? "bg-up/15 text-up"
                            : turn.verdictCard.stance === "回避"
                            ? "bg-down/15 text-down"
                            : "bg-gold/15 text-gold"
                        }`}
                      >
                        {turn.verdictCard.stance}
                      </span>
                    </div>
                    <div className="text-ink1">
                      <span className="font-semibold text-optic">触发价位：</span>
                      {turn.verdictCard.trigger_zone}
                    </div>
                    <div className="text-ink1">
                      <span className="font-semibold text-down">失效证伪：</span>
                      {turn.verdictCard.invalidation_rule}
                    </div>
                    <div className="text-ink2">
                      <span className="font-semibold text-purpleWarn">反方风险：</span>
                      {turn.verdictCard.bear_risk}
                    </div>
                  </div>
                )}

                {turn.stopped && (
                  <div className="text-[10px] text-gold">已按你的指令停止继续生成</div>
                )}

                {/* Inline Stock-Picking Cards (when chat ran stock screening) */}
                {turn.picks && turn.picks.length > 0 && (
                  <div className="space-y-1.5 border-t border-hairline/80 pt-2">
                    <div className="text-[10.5px] font-semibold text-ink2">
                      本次核验筛出的候选标的（点击右侧查看完整证据链）：
                    </div>
                    <div className="grid grid-cols-1 gap-1.5">
                      {turn.picks.map((p) => {
                        const px = Number(p.quant_facts.price ?? 0);
                        const pct = Number(p.quant_facts.pct_chg ?? 0);
                        return (
                          <div
                            key={p.pick_id}
                            onClick={() => onSelectPick(p)}
                            className="flex cursor-pointer flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline bg-subtle/70 px-2.5 py-1.5 transition-colors hover:border-optic/60"
                          >
                            <div className="flex min-w-0 items-center gap-1.5 text-[11px]">
                              <span
                                className={`rounded border px-1.5 py-0.5 text-[9.5px] font-bold ${gradeCls(p.grade)}`}
                              >
                                {gradeTitle(p.grade)}
                              </span>
                              <span className="font-bold text-ink1">{p.name}</span>
                              <span className="font-mono-num text-[10px] text-ink2">
                                {shortCode(p.symbol)}
                              </span>
                              {px > 0 && (
                                <span className="font-mono-num text-[10.5px] text-ink1">
                                  {fmtPrice(px)}
                                </span>
                              )}
                              <span
                                className={`font-mono-num text-[10.5px] font-bold ${
                                  pct >= 0 ? "text-up" : "text-down"
                                }`}
                              >
                                {fmtPct(pct)}
                              </span>
                            </div>
                            <div
                              className="flex items-center gap-1"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <button
                                type="button"
                                onClick={() => onPickAction(p, "ADD_RESEARCH_POOL")}
                                className="inline-flex items-center gap-0.5 rounded border border-optic/45 bg-optic/10 px-1.5 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                              >
                                <FolderPlus className="h-2.5 w-2.5" />
                                入作战池
                              </button>
                              <button
                                type="button"
                                onClick={() => onPickAction(p, "ADD_WATCHLIST")}
                                className="inline-flex items-center gap-0.5 rounded border border-hairline bg-panel px-1.5 py-0.5 text-[10px] text-ink1 hover:border-gold"
                              >
                                <Star className="h-2.5 w-2.5 text-gold" />
                                加自选
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Inline Action Proposals */}
                {turn.proposals && turn.proposals.length > 0 && (
                  <div className="space-y-1.5 border-t border-hairline/80 pt-2">
                    {turn.proposals.map((prop: AgentProposalItem) => {
                      const decision = resolvedProposalIds[prop.proposal_id];
                      return (
                        <div
                          key={prop.proposal_id}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gold/45 bg-gold/10 px-2.5 py-2 text-[11px]"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="font-semibold text-ink1">{prop.title}</div>
                            <div className="mt-0.5 truncate text-[10.5px] text-ink2">
                              {prop.rationale}
                            </div>
                          </div>
                          {decision ? (
                            <span className="shrink-0 rounded bg-panel px-2 py-0.5 text-[10px] font-semibold text-ink2">
                              {decision === "ACCEPT" ? "✓ 已采纳写回" : "已忽略"}
                            </span>
                          ) : (
                            <div className="flex shrink-0 items-center gap-1">
                              <button
                                type="button"
                                onClick={() => onResolveProposal(prop.proposal_id, "ACCEPT")}
                                className="inline-flex items-center gap-0.5 rounded bg-optic px-2 py-1 text-[10.5px] font-semibold text-slate-950 hover:opacity-90"
                              >
                                <Check className="h-3 w-3" />
                                一键采纳
                              </button>
                              <button
                                type="button"
                                onClick={() => onResolveProposal(prop.proposal_id, "REJECT")}
                                className="rounded border border-hairline bg-panel px-2 py-1 text-[10.5px] text-ink2 hover:text-ink1"
                              >
                                忽略
                              </button>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Footer Actions (Copy) */}
                {!turn.isStreaming && turn.text && (
                  <div className="flex items-center justify-between border-t border-hairline/50 pt-1.5 text-[10px] text-ink2">
                    <span
                      className={`rounded px-1.5 py-0.5 font-medium ${
                        turn.engineMode?.includes("大模型")
                          ? "bg-optic/12 text-optic"
                          : "bg-subtle text-ink2"
                      }`}
                    >
                      {turn.engineMode?.includes("大模型") ? "来源：大模型双视角" : "来源：量化规则视图"}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        onCopyText(turn.text);
                        setCopiedId(turn.id);
                        window.setTimeout(
                          () => setCopiedId((cur) => (cur === turn.id ? null : cur)),
                          1600
                        );
                      }}
                      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-subtle hover:text-ink1"
                    >
                      {copiedId === turn.id ? (
                        <>
                          <Check className="h-2.5 w-2.5 text-down" />
                          已复制
                        </>
                      ) : (
                        <>
                          <Copy className="h-2.5 w-2.5" />
                          复制结论
                        </>
                      )}
                    </button>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Bottom Composer with Clear Login Guidance */}
      <div className="border-t border-hairline bg-panel p-2.5">
        {!authenticated ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-optic/35 bg-optic/8 px-3 py-2 text-[11px]">
            <div className="flex items-center gap-2 text-ink1">
              <Lock className="h-3.5 w-3.5 shrink-0 text-optic" />
              <span>登录后即可开启参谋实时对话、盘面核验与一键入作战池</span>
            </div>
            <button
              type="button"
              onClick={onRequireLogin}
              className="shrink-0 rounded-md bg-optic px-3 py-1 text-[11px] font-bold text-slate-950 hover:opacity-90"
            >
              立即登录 / 注册
            </button>
          </div>
        ) : (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (streaming) return;
              onSendMessage();
            }}
            className="flex items-center gap-2"
          >
            <input
              type="text"
              value={chatInput}
              onChange={(e) => onChangeChatInput(e.target.value)}
              placeholder={
                focusedSymbol
                  ? `针对 ${focusLabel} 提问，如“明天回踩5日线能低吸吗？帮我生成止损提醒”`
                  : "输入题材找核心股、输入股票问买卖点，或直接问今天仓位建议..."
              }
              className="min-w-0 flex-1 rounded-lg border border-hairline bg-subtle px-3 py-1.5 text-xs text-ink1 placeholder:text-ink2 focus:border-optic focus:outline-none"
            />
            {streaming ? (
              <button
                type="button"
                onClick={onStopStreaming}
                className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-up/50 bg-up/15 px-3 py-1.5 text-xs font-semibold text-up hover:bg-up/25"
              >
                <Square className="h-3 w-3 fill-current" />
                停止
              </button>
            ) : (
              <button
                type="submit"
                disabled={!chatInput.trim()}
                className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-optic px-3 py-1.5 text-xs font-semibold text-slate-950 hover:opacity-90 disabled:opacity-40"
              >
                <Send className="h-3.5 w-3.5" />
                发送
              </button>
            )}
          </form>
        )}
      </div>
    </section>
  );
}
