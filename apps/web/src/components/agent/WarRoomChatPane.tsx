"use client";

import { answerKind, canReference } from "@/lib/researchSource";

import { useEffect, useRef, useState } from "react";
import { CheckCircle2, ChevronDown, ChevronUp, Copy, Loader2, RotateCcw, Sparkles, X } from "lucide-react";
import { AdvisorBridge, AdvisorSymbol } from "./AdvisorBridge";
import { addQuestion } from "@/stores/advisorThreads";
import { AdvisorComposer, AdvisorIdeas, AdvisorPicks } from "./AdvisorChatControls";
import { WarRoomProposalCard } from "./WarRoomProposalCard";
import type { AgentPickItem, AgentProposalItem, ResolveSuggestion } from "@/types/tradingAgent";
import { FormattedWarRoomText, shortCode, type WarRoomChatTurn } from "./warRoomFormat";

interface WarRoomChatPaneProps {
  authenticated: boolean;
  focusedSymbol: string;
  focusedName: string;
  deepConsult: boolean;
  streaming: boolean;
  turns: WarRoomChatTurn[];
  chatInput: string;
  suggestions: Record<string, AgentProposalItem>;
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
  onResolveProposal: ResolveSuggestion;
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
  suggestions,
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
  const [expandedEvidence, setExpandedEvidence] = useState<Record<string, boolean>>({});
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const follow = useRef(true);
  const [clear, setClear] = useState(false);
  useEffect(() => {
    follow.current = true;
    setClear(false);
    setExpandedEvidence({});
  }, [focusedSymbol]);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const latest = turns.at(-1);
    if (latest?.isStreaming && !latest.text && !latest.tools?.length) follow.current = true;
    if (follow.current) el.scrollTop = el.scrollHeight;
  }, [turns, streaming, focusedSymbol]);

  const focusLabel = focusedSymbol
    ? focusedName
      ? `${focusedName}(${shortCode(focusedSymbol)})`
      : shortCode(focusedSymbol)
    : "";

  const addIdea = (prompt: string) => {
    if (!authenticated) return onRequireLogin();
    onChangeChatInput(addQuestion(chatInput, prompt));
    scrollRef.current?.closest("section")?.querySelector("textarea")?.focus();
  };

  return (
    <section
      className={`flex min-h-0 flex-col bg-rail ${
        embeddedInDrawer ? "flex-1" : "border-r border-hairline lg:col-span-5"
      }`}
    >
      {/* Focused Stock & Consultation Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 bg-panel px-4 py-2.5 text-xs">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {!embeddedInDrawer && (
            <span className="inline-flex items-center gap-1.5 font-bold text-ink1">
              <Sparkles className="h-3.5 w-3.5 text-optic" />
              实时参谋对话
            </span>
          )}

          {focusedSymbol ? (
            <span className="inline-flex items-center gap-2 rounded-xl bg-optic/10 px-2.5 py-1.5 text-xs font-semibold text-optic">
              <span className="font-mono-num">{focusLabel}</span>
              <button
                type="button"
                onClick={onClearFocusedSymbol}
                title="取消锁定个股，改为全市场视角"
                className="rounded p-1 hover:bg-optic/20"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ) : (
            <AdvisorSymbol choose={onChangeFocusedSymbol} />
          )}
        </div>

        <div className="flex items-center gap-2">
          <label
            title="从支持条件和反向证据两侧核对分歧"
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
              onClick={() => setClear(true)}
              title="清空本地对话"
              className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10.5px] text-ink2 hover:bg-subtle hover:text-ink1"
            >
              <RotateCcw className="h-3 w-3" />
              清空
            </button>
          )}
        </div>
      </div>

      {clear && (
        <div role="status" className="flex flex-wrap items-center gap-2 bg-gold/10 px-4 py-2 text-xs">
          <span>清空此处的对话？草稿和已保存的记录会保留。</span>
          <button type="button" className="desk-button ml-auto" onClick={() => setClear(false)}>
            取消
          </button>
          <button
            type="button"
            className="desk-button !text-gold"
            onClick={() => {
              setClear(false);
              onClearTurns();
            }}
          >
            确认清空
          </button>
        </div>
      )}

      {/* Scrollable Real-Time Conversation Stream */}
      <div
        ref={scrollRef}
        onScroll={(e) => {
          const list = e.currentTarget;
          follow.current = list.scrollHeight - list.scrollTop - list.clientHeight < 72;
        }}
        className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 text-xs"
      >
        {turns.length === 0 ? (
          <AdvisorIdeas name={focusLabel} insert={addIdea} />
        ) : (
          turns.map((turn) => {
            if (turn.role === "user") {
              return (
                <div key={turn.id} className="flex justify-end">
                  <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl bg-optic/15 px-4 py-3 text-[13px] leading-relaxed text-ink1">
                    {turn.text}
                  </div>
                </div>
              );
            }

            const toolCount = turn.tools?.length ?? 0;
            const personaCount = turn.personas?.length ?? 0;
            const completeCount = turn.tools?.filter((step) => step.ok).length ?? 0;
            const usable = canReference(turn);
            const hasEvidence = toolCount > 0 || personaCount > 0;
            const isExpanded = Boolean(expandedEvidence[turn.id]);

            return (
              <div
                key={turn.id}
                data-no-study={!usable ? "" : undefined}
                className="space-y-2 rounded-2xl bg-panel p-3"
              >
                {/* Collapsible Top Evidence & Live Progress Bar */}
                {(turn.isStreaming || hasEvidence) && (
                  <div className="rounded-lg border border-hairline/80 bg-subtle/60">
                    <button
                      type="button"
                      disabled={!hasEvidence}
                      onClick={() => setExpandedEvidence((prev) => ({ ...prev, [turn.id]: !prev[turn.id] }))}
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
                            : `核验完成 ${completeCount}/${toolCount} 项${personaCount > 0 ? " · " + personaCount + " 个视角" : ""}`}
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
                {usable && turn.verdictCard && (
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

                {turn.stopped && <p className="text-xs text-gold">回答已停止，未完成部分仅供查看。</p>}
                {turn.interrupted && <p className="text-xs text-gold">对话中断，此段不会带入研究。</p>}
                {usable && turn.replaced && (
                  <p className="text-xs text-ink2">模型回答不完整，已重新按规则核验。</p>
                )}

                {!!turn.picks?.length && (
                  <AdvisorPicks picks={turn.picks} inspect={onSelectPick} add={onPickAction} />
                )}

                {turn.proposals?.map((prop) => (
                  <WarRoomProposalCard
                    key={prop.proposal_id}
                    proposal={suggestions[prop.proposal_id] ?? prop}
                    onResolve={onResolveProposal}
                  />
                ))}

                {/* Footer Actions (Copy) */}
                {!turn.isStreaming && !turn.stopped && !turn.interrupted && turn.text && (
                  <div className="flex items-center justify-between pt-1.5 text-[10px] text-ink2">
                    <span
                      className={`rounded px-1.5 py-0.5 font-medium ${
                        answerKind(turn.engineMode) === "model"
                          ? "bg-optic/12 text-optic"
                          : "bg-subtle text-ink2"
                      }`}
                    >
                      {answerKind(turn.engineMode) === "model"
                        ? "大模型研判"
                        : usable
                          ? "量化规则视图"
                          : "来源待核对"}
                    </span>
                    <button
                      type="button"
                      onClick={() => onCopyText(turn.text)}
                      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-subtle hover:text-ink1"
                    >
                      <Copy className="h-3 w-3" />
                      复制结论
                    </button>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {authenticated && focusedSymbol && (
        <AdvisorBridge
          key={focusedSymbol}
          symbol={focusedSymbol}
          turns={turns}
          input={chatInput}
          busy={streaming}
          insert={onChangeChatInput}
        />
      )}
      <AdvisorComposer
        authenticated={authenticated}
        name={focusLabel}
        streaming={streaming}
        text={chatInput}
        change={onChangeChatInput}
        send={() => onSendMessage()}
        stop={onStopStreaming}
        login={onRequireLogin}
      />
    </section>
  );
}
