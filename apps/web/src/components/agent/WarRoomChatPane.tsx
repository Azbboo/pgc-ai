"use client";

import { ChanMiniChartCard } from "@/components/advisor/ChanMiniChartCard";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { AdvisorThinkingBlock } from "@/components/advisor/AdvisorThinkingBlock";
import { AdvisorActionCards } from "@/components/advisor/AdvisorActionCards";
import { AdvisorDebateCards } from "@/components/advisor/AdvisorDebateCards";
import { AdvisorDegradedBanner } from "@/components/advisor/AdvisorDegradedBanner";
import { displayModelLabel, readable } from "@/components/advisor/advisorTypes";
import { AdvisorFallbackNotice } from "@/components/advisor/AdvisorFallbackNotice";
import type { ChatModelOption } from "@/lib/chatModelsApi";
import { AdvisorControlStrip } from "@/components/advisor/AdvisorControlStrip";
import type { AdvisorLens, AdvisorThoughtState } from "@/components/advisor/advisorTypes";
import { answerKind, canReference } from "@/lib/researchSource";

import { useEffect, useRef, useState } from "react";
import { Copy, RotateCcw, Sparkles, X } from "lucide-react";
import { AdvisorBridge, AdvisorSymbol } from "./AdvisorBridge";
import { addQuestion } from "@/stores/advisorThreads";
import { AdvisorComposer, AdvisorIdeas, AdvisorPicks } from "./AdvisorChatControls";
import { WarRoomProposalCard } from "./WarRoomProposalCard";
import type { AgentPickItem, AgentProposalItem, ResolveSuggestion } from "@/types/tradingAgent";
import { FormattedWarRoomText, shortCode, type WarRoomChatTurn } from "./warRoomFormat";

interface WarRoomChatPaneProps {
  modelId?: string;
  modelOptions?: ChatModelOption[];
  onModelChange?: (id: string) => void;
  authenticated: boolean;
  focusedSymbol: string;
  focusedName: string;
  lens: AdvisorLens;
  onLens: (v: AdvisorLens) => void;
  deepConsult: boolean;
  streaming: boolean;
  turns: WarRoomChatTurn[];
  chatInput: string;
  suggestions: Record<string, AgentProposalItem>;
  embeddedInDrawer?: boolean;
  onCloseDrawer?: () => void;
  onChangeFocusedSymbol: (symbol: string) => void;
  onClearFocusedSymbol: () => void;
  onToggleDeepConsult: (next: boolean) => void;
  onChangeChatInput: (val: string) => void;
  onSendMessage: (overrideText?: string, overrideSymbol?: string, retry?: AdvisorThoughtState) => void;
  onStopStreaming: () => void;
  onClearTurns: () => void;
  onRequireLogin: () => void;
  onSelectPick: (pick: AgentPickItem) => void;
  onPickAction: (pick: AgentPickItem, action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST") => void;
  onResolveProposal: ResolveSuggestion;
  onCopyText: (text: string) => void;
}

const ticker = /(?:^|[^0-9])\d{6}(?!\d)/;
const stockTerms = /个股|这只|该股|这票|诊股|股价|持仓股|目标价/;
const researchTerms = /持仓|背驰|中枢|分型|[一二三][买卖]|止损|买入|卖出|支撑位|压力位|走势|能买|怎么看|怎么样|分析一下|涨停了吗|有机会吗/;
// Remove only recognized review vocabulary. A market term cannot exempt a second, unknown subject.
const reviewWords = [
  /请问|帮我|复盘|分析|看看|看下|查一下|研究|总结|回顾|解读|继续看|继续|展开|补充|详细说|再说|再讲讲|谢谢|好的/g,
  /全市场|大盘|盘面|指数|沪深|上证|深证|创业板指?|科创(?:板|50)|情绪|主线|板块|行业|市场|策略|交易纪律|大势|题材|风格|轮动|仓位管理/g,
  /涨跌分布|涨跌停|连板|竞价|量能|成交额?|放量|缩量|资金|热点|走势|背驰|中枢|分型|[一二三][买卖]|买点|卖点|机会|风险|结构|情况/g,
  /今日|今天|明天|昨天|本周|本月|最近|一下|有没有|如何|怎么样|怎么看|怎么做|有何|是否|哪些|能否|当前|短线|中线/g,
];

function unknownSubject(text: string) {
  const rest = reviewWords.reduce((value, words) => value.replace(words, " "), text);
  return /[\u4e00-\u9fff]{2,}/.test(rest);
}

function containsStock(turn: WarRoomChatTurn | undefined, sensitive: (text?: string) => boolean) {
  if (!turn) return false;
  const tools = turn.toolSteps ?? turn.tools;
  return !!(
    turn.symbol || turn.chanMeta || turn.chartAnchors?.length || turn.picks?.length ||
    turn.actionCards?.some(card => card.symbol) || turn.proposals?.some(item => item.symbol) ||
    tools?.some(step => step.tool.startsWith("get_stock_") || sensitive(step.label)) ||
    [turn.text, turn.question, turn.statusLabel, turn.thought].some(sensitive)
  );
}

export function WarRoomChatPane({
  modelId,
  onModelChange,
  modelOptions,
  authenticated,
  focusedSymbol,
  focusedName,
  deepConsult,
  lens,
  onLens,
  streaming,
  turns,
  chatInput,
  suggestions,
  embeddedInDrawer = false,
  onCloseDrawer,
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
  const privacyMode = useTerminalStore(s => s.privacyMode);
  const hidden = useTerminalStore(s => s.hideSymbols || s.hideResearch);
  const recentSymbols = useTerminalStore(s => s.recentSymbols);
  const watchlistItems = useTerminalStore(s => s.watchlistItems);
  const researchPool = useTerminalStore(s => s.researchPool);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const follow = useRef(true);
  const [clear, setClear] = useState(false);
  useEffect(() => {
    follow.current = true;
    setClear(false);
  }, [focusedSymbol]);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const latest = turns.at(-1);
    if (latest?.isStreaming && !latest.text && !latest.tools?.length) follow.current = true;
    if (follow.current) el.scrollTop = el.scrollHeight;
  }, [turns, streaming, focusedSymbol]);

  if (privacyMode) return <div role="status" className="p-4 text-sm text-ink2">隐私保护已开启，参谋对话已隐藏</div>;
  if (hidden && focusedSymbol) return (
    <div className="space-y-3 p-4 text-sm text-ink2">
      <p role="status">隐私保护已开启，个股研判已隐藏</p>
      <button type="button" className="desk-button" onClick={onClearFocusedSymbol}>切换全市场复盘</button>
    </div>
  );

  // Only use names already held locally. Never query a directory to mask a draft.
  const names = hidden ? [focusedName, ...[...recentSymbols, ...watchlistItems, ...researchPool].map(s => s.name)] : [];
  const sensitive = (text?: string) => !!text && (ticker.test(text) || stockTerms.test(text) ||
    names.some(name => name && text.includes(name)) || (researchTerms.test(text) && unknownSubject(text)));
  const stockQuestion = (text?: string) => !!text && (sensitive(text) || unknownSubject(text));
  const maskDraft = hidden && stockQuestion(chatInput);
  const focusLabel = focusedSymbol
    ? focusedName
      ? `${focusedName}(${shortCode(focusedSymbol)})`
      : shortCode(focusedSymbol)
    : "";

  const addIdea = (prompt: string) => {
    if (!authenticated) return onRequireLogin();
    onChangeChatInput(addQuestion(maskDraft ? "" : chatInput, prompt));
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
            <span className="inline-flex items-center gap-2 rounded-subtle bg-optic/10 px-2.5 py-1.5 text-xs font-semibold text-optic">
              <span className="font-mono-num">{focusLabel}</span>
              <button
                type="button"
                onClick={onClearFocusedSymbol}
                title="取消锁定个股，改为全市场视角"
                className="rounded-subtle p-1 hover:bg-optic/20"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ) : (
            hidden ? <span>全市场复盘</span> : <AdvisorSymbol choose={onChangeFocusedSymbol} />
          )}
        </div>

        <div className="flex items-center gap-2">
          {turns.length > 0 && !streaming && (
            <button
              type="button"
              onClick={() => setClear(true)}
              title="清空本地对话"
              className="inline-flex items-center gap-0.5 rounded-subtle px-1.5 py-0.5 text-[11px] text-ink2 hover:bg-subtle hover:text-ink1"
            >
              <RotateCcw className="h-3 w-3" />
              清空
            </button>
          )}
        </div>
      </div>

      <AdvisorControlStrip
        modelId={modelId}
        onModelChange={onModelChange}
        modelOptions={modelOptions}
        lens={lens}
        onLens={onLens}
        deepConsult={deepConsult}
        onDeep={onToggleDeepConsult}
        authenticated={authenticated}
        disabled={streaming}
        badges={hidden ? undefined : turns.findLast((t) => t.privateBadges)?.privateBadges}
      />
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
          turns.map((turn, i) => {
            if (hidden && (containsStock(turn, sensitive) || stockQuestion(turn.question) ||
                (turn.role === "user" && (stockQuestion(turn.text) || containsStock(turns[i + 1], sensitive))) ||
                (turn.role === "advisor" && turns[i - 1]?.role === "user" && stockQuestion(turns[i - 1].text)))) {
              return <p key={turn.id} className="text-xs text-ink2">隐私保护已开启，个股研判已隐藏</p>;
            }
            if (turn.role === "user") {
              return (
                <div key={turn.id} className="flex justify-end">
                  <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-subtle bg-optic/15 px-4 py-3 text-[13px] leading-relaxed text-ink1">
                    {turn.text}
                  </div>
                </div>
              );
            }

            const usable = canReference(turn);
            return (
              <div
                key={turn.id}
                data-no-study={!usable ? "" : undefined}
                className="space-y-2 rounded-subtle bg-panel p-3"
              >
                <AdvisorThinkingBlock
                  state={{ ...turn, toolSteps: turn.toolSteps ?? turn.tools }}
                  busy={turn.isStreaming}
                />
                <AdvisorDebateCards state={turn} />
                <AdvisorFallbackNotice state={turn} />
                {turn.degraded ? (
                  <AdvisorDegradedBanner
                    info={turn.degraded}
                    disabled={streaming}
                    retry={() => onSendMessage(turn.question, focusedSymbol, turn)}
                  />
                ) : (
                  turn.text && <FormattedWarRoomText text={readable(turn.text)} streaming={!!turn.isStreaming} />
                )}
                {!hidden && !turn.isStreaming && !turn.stopped && !turn.interrupted && !turn.degraded && turn.text &&
                  turn.symbol && /^\d{6}\.(SH|SZ|BJ)$/.test(turn.symbol) &&
                  (!turn.chanMeta || turn.chanMeta.symbol === turn.symbol) &&
                  (turn.lens === "trend_chan" || !!turn.chartAnchors?.length) && (
                    <ChanMiniChartCard symbol={turn.symbol} context={turn.chanMeta}
                      anchors={turn.chartAnchors} onCloseDrawer={onCloseDrawer} />
                  )}
                {usable && <AdvisorActionCards state={turn} turnId={turn.id} />}
                {turn.stopped && <p className="text-xs text-gold">回答已停止，未完成部分仅供查看。</p>}
                {turn.interrupted && <p className="text-xs text-gold">对话中断，此段不会带入研究。</p>}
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
                {!turn.degraded && !turn.isStreaming && !turn.stopped && !turn.interrupted && turn.text && (
                  <div className="flex items-center justify-between pt-1.5 text-[10px] text-ink2">
                    <span
                      className={`rounded-subtle px-1.5 py-0.5 font-medium ${
                        answerKind(turn.engineMode) === "model" ? "bg-optic/10 text-optic" : "bg-subtle text-ink2"
                      }`}
                    >
                      {answerKind(turn.engineMode) === "model"
                        ? "大模型研判"
                        : usable
                          ? "量化规则视图"
                          : "来源待核对"}
                    </span>
                    {turn.modelLabel && <span className="min-w-0 flex-1 truncate px-2">{displayModelLabel(turn.modelLabel)}</span>}
                    <button
                      type="button"
                      onClick={() => onCopyText(readable(turn.text))}
                      className="inline-flex items-center gap-1 rounded-subtle px-1.5 py-0.5 hover:bg-subtle hover:text-ink1"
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
      {maskDraft && <p role="status" className="px-3 text-xs text-ink2">个股草稿已隐藏，可重新输入复盘问题</p>}
      <AdvisorComposer
        authenticated={authenticated}
        name={focusLabel}
        streaming={streaming}
        text={maskDraft ? "" : chatInput}
        change={onChangeChatInput}
        send={() => { if (!maskDraft) onSendMessage(); }}
        stop={onStopStreaming}
        login={onRequireLogin}
      />
    </section>
  );
}
