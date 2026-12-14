"use client";

import { composing } from "@/lib/composition";
import { canReference } from "@/lib/researchSource";

import { useQueryClient } from "@tanstack/react-query";

import { useStudy, onChart } from "@/hooks/useStudy";
import { useCopilotDrafts } from "@/stores/copilotDrafts";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUp,
  ArrowUpRight,
  Pin,
  PinOff,
  Check,
  ChevronDown,
  Copy,
  FileText,
  Lightbulb,
  LoaderCircle,
  Radar,
  Radio,
  RotateCcw,
  Square,
} from "lucide-react";
import { copyTextSafe } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AgentChatMessage, SentinelPushItem } from "@/types/terminal";
import { extractTacticalFromText } from "./tacticalExtractor";
import { useReferencePrice } from "./useChartQuote";
import { TacticalLaunch } from "./TacticalLaunch";
import styles from "./CopilotConversation.module.css";
import { RelatedStudies } from "./RelatedStudies";
import { CopilotStart, CopilotPrompts, CopilotSpark } from "./CopilotStart";

interface ConversationProps {
  name: string;
  symbol: string;
  active: boolean;
  locked: boolean;
  onToggleLock: () => void;
  onAsk: (question: string) => boolean;
  onReview: () => void;
  onStop: () => void;
  pending: "diagnose" | "review" | "sentinel" | null;
  sourceLabel: (engine?: string) => string;
  bulletin?: SentinelPushItem;
}

function FormattedAgentText({ text }: { text: string }) {
  return (
    <div className="space-y-1 text-[13px] leading-[1.75] text-ink1 [overflow-wrap:anywhere]">
      {text.split("\n").map((raw, i) => {
        const line = raw.trim();
        if (!line) return <div key={i} className="h-1" />;
        const isTitle = /^#{1,4} /.test(line);
        const bullet = line.startsWith("- ");
        const value = line.replace(/^(#{1,4}|-) /, "");
        return (
          <p key={i} className={isTitle ? "pt-1 font-semibold" : bullet ? "pl-3 -indent-3" : ""}>
            {bullet && <span className="mr-1.5 text-optic">•</span>}
            {value.split(/(\*\*[^*]+\*\*|[+-]?\d+(?:\.\d+)?%?)/g).map((part, j) => {
              if (part.startsWith("**")) return <strong key={j}>{part.slice(2, -2)}</strong>;
              if (/^[+-]?\d/.test(part))
                return (
                  <span key={j} className="font-mono-num">
                    {part}
                  </span>
                );
              return part;
            })}
          </p>
        );
      })}
    </div>
  );
}

function Reply({ msg, source, inProgress, livePrice }: {
  msg: AgentChatMessage; source: string; inProgress: boolean; livePrice?: number | null;
}) {
  const [copied, setCopied] = useState(false);
  const ready = !inProgress && msg.role === "assistant" && !!msg.symbol && !("streaming" in msg && msg.streaming);
  const extracted = useMemo(() => ready ? extractTacticalFromText(msg.content, livePrice) : null,
    [ready, msg.content, livePrice]);
  const pushToast = useTerminalStore((s) => s.pushToast);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1800);
    return () => window.clearTimeout(timer);
  }, [copied]);

  const handleCopy = async () => {
    if (await copyTextSafe(msg.content)) setCopied(true);
    else pushToast({ title: "复制失败，请手动选中文本", tone: "warn" });
  };

  return (
    <article data-no-study={!msg.symbol || !canReference(msg) || inProgress ? "" : undefined}>
      <div className="mb-2 flex flex-wrap items-center gap-1.5 text-xs text-ink2">
        <CopilotSpark />
        <strong className="text-ink1">{msg.agent}</strong>
        {!msg.symbol && <span>全市场复盘</span>}
        {msg.symbol && <span className="font-mono-num">{msg.symbol.split(".")[0]}</span>}
        <span className="font-mono-num ml-auto">{msg.ts}</span>
      </div>
      <FormattedAgentText text={msg.content} />
      <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-xs text-ink2">
        {inProgress ? (
          <span role="status" className="flex items-center gap-1">
            <LoaderCircle size={13} className="motion-safe:animate-spin" />
            正在分析…
          </span>
        ) : (
          <>
            <span>{source}</span>
            {extracted && msg.symbol && (
              <TacticalLaunch symbol={msg.symbol} sourceLabel="副驾驶点位" levels={extracted} />
            )}
            <button
              type="button"
              onClick={handleCopy}
              title="复制回答"
              className="flex items-center gap-1 rounded px-1 py-1 hover:bg-subtle hover:text-ink1"
            >
              {copied ? <Check size={13} className="text-statusSuccess" /> : <Copy size={13} />}
              {copied ? "已复制" : "复制"}
            </button>
          </>
        )}
      </div>
    </article>
  );
}

function Bulletin({ item, source }: { item: SentinelPushItem; source: string }) {
  const [expanded, setExpanded] = useState(item.id.startsWith("sent-manual-"));
  const selectStock = useTerminalStore((s) => s.selectStock);
  const summary = item.content.split("\n")[0].replace(/^【盯盘哨兵[^】]*】\s*触发信号[：:]\s*/, "");
  return (
    <div className="shrink-0 border-b border-hairline bg-gold/[.035]">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="block w-full space-y-1 px-4 py-3 text-left text-xs hover:bg-gold/5"
      >
        <span className="flex items-center gap-1.5">
          <Radio size={15} aria-hidden="true" className="text-gold" />
          <span className="font-semibold text-gold">异动快评</span>
          {item.symbol && <span className="font-mono-num text-ink2">{item.symbol.split(".")[0]}</span>}
          <span className="font-mono-num ml-auto text-ink2">{item.ts}</span>
          <ChevronDown
            size={15}
            className={`text-ink2 transition-transform ${expanded ? "rotate-180" : ""}`}
          />
        </span>
        {!expanded && <span className="block truncate text-ink2">{summary || item.title}</span>}
      </button>
      {expanded && (
        <div className="max-h-[33dvh] overflow-y-auto overscroll-contain px-4 pb-3">
          <FormattedAgentText text={item.content} />
          <div className="mt-2 flex items-center justify-between text-xs text-ink2">
            <span>{source}</span>
            {item.symbol && (
              <button
                type="button"
                data-preview-symbol={item.symbol}
                onClick={() => selectStock(item.symbol, false)}
                className="flex items-center gap-1 rounded py-1 text-optic hover:underline"
              >
                查看走势 <ArrowUpRight size={13} />
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export function CopilotConversation({
  name,
  symbol,
  active,
  locked,
  onToggleLock,
  onAsk,
  onReview,
  onStop,
  pending,
  sourceLabel,
  bulletin,
}: ConversationProps) {
  const agentMessages = useTerminalStore((s) => s.agentMessages);
  const livePrice = useReferencePrice(symbol);
  const clear = () =>
    useTerminalStore.setState((s) => ({
      agentMessages: s.agentMessages.filter((m) => m.symbol !== symbol && !m.id.startsWith("rev-")),
    }));
  const messages = agentMessages.filter(
    (msg) =>
      (msg.symbol === symbol || (!msg.symbol && msg.id.startsWith("rev-"))) &&
      !msg.id.startsWith("welcome-agent")
  );
  const isEmpty = !messages.length;
  const [showPrompts, setShowPrompts] = useState(false);
  const draft = useCopilotDrafts((s) => s.bySymbol[symbol] ?? "");
  const setDraft = (value: string) => useCopilotDrafts.getState().set(symbol, value);
  const study = useStudy();
  const client = useQueryClient();
  const start = () => {
    const turns = messages.filter(
      (m) => m.symbol === symbol && m.content.trim() && (m.role === "user" || canReference(m))
    );
    const question =
      draft.trim() || turns.findLast((m) => m.role === "user")?.content || "核查近期行情、行业表现和风险。";
    const excerpt = turns
      .slice(-4)
      .map(
        (m) =>
          (m.role === "user" ? "我" : sourceLabel(m.engineMode) + "（待核验）") +
          " · " +
          m.ts +
          "　" +
          m.content
      )
      .join("\n");
    study({
      symbols: [symbol],
      focus: symbol,
      question,
      source: "看盘副驾驶 · " + name,
      locked: true,
      excerpt,
      ...onChart(symbol, client),
    });
  };
  const list = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const last = messages.at(-1);
  const busy = Boolean(pending);

  useEffect(() => {
    if (!active || !list.current || !last) return;
    if (follow.current || last.role === "user") list.current.scrollTop = list.current.scrollHeight;
  }, [last, active, showPrompts]);

  const submit = (question: string, fromInput = false) => {
    if (!onAsk(question)) return;
    if (fromInput) setDraft("");
    setShowPrompts(false);
    follow.current = true;
  };

  return (
    <div
      data-research-symbols={symbol}
      className={active ? `${styles.conversation} flex min-h-0 flex-1 flex-col` : "hidden"}
    >
      {active && <RelatedStudies symbol={symbol} />}
      {bulletin && <Bulletin key={bulletin.id} item={bulletin} source={sourceLabel(bulletin.engineMode)} />}
      {active && isEmpty && (
        <CopilotStart key={symbol} name={name} symbol={symbol} onAsk={submit} disabled={busy} />
      )}
      {!isEmpty && (
        <div
          ref={list}
          onScroll={(e) => {
            const el = e.currentTarget;
            follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
          }}
          className="flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain"
        >
          <div role="log" aria-label="诊股对话" className="space-y-5 p-4">
            {messages.map((msg) =>
              msg.role === "user" ? (
                <div
                  key={msg.id}
                  className="ml-auto w-fit max-w-[90%] rounded-xl rounded-tr-sm bg-optic/15 px-3 py-2"
                >
                  <div className="font-mono-num mb-1 flex justify-between gap-2 text-[11px] text-ink2">
                    <span>{msg.symbol?.split(".")[0]}</span>
                    <span>{msg.ts}</span>
                  </div>
                  <p className="whitespace-pre-wrap text-[13px] leading-relaxed text-ink1 [overflow-wrap:anywhere]">
                    {msg.content}
                  </p>
                </div>
              ) : (
                <Reply
                  key={msg.id}
                  msg={msg}
                  livePrice={livePrice}
                  source={sourceLabel(msg.engineMode)}
                  inProgress={pending === "diagnose" && msg === last}
                />
              )
            )}
          </div>
        </div>
      )}
      {!isEmpty && showPrompts && <CopilotPrompts name={name} onAsk={submit} disabled={busy} />}

      <div className={styles.composer}>
        {(pending === "review" || pending === "sentinel") && (
          <div role="status" className="mb-2 flex items-center gap-1.5 text-optic">
            <LoaderCircle size={14} className="motion-safe:animate-spin" />
            {pending === "review" ? "正在生成盘后复盘…" : "正在解读异动…"}
          </div>
        )}
        {!isEmpty && (
          <div className={styles.tools}>
            <span className="truncate text-ink1">{name}</span>
            {name !== symbol.split(".")[0] && <span className="font-mono-num">{symbol.split(".")[0]}</span>}
            <button
              type="button"
              title="保存至研究档案"
              disabled={busy}
              className="shrink-0 text-optic"
              onClick={() => {
                useTerminalStore.getState().selectStock(symbol, false);
                useTerminalStore.getState().setActiveView("research");
              }}
            >
              存档
            </button>
            <button
              type="button"
              disabled={busy}
              title="常用问题"
              aria-pressed={showPrompts}
              className="ml-auto rounded p-1 hover:bg-subtle hover:text-optic aria-pressed:text-optic"
              onClick={() => {
                follow.current = true;
                setShowPrompts(!showPrompts);
              }}
            >
              <Lightbulb size={15} />
            </button>
            <button
              type="button"
              title="清空当前个股对话"
              disabled={busy}
              className="rounded p-1 hover:bg-subtle hover:text-optic disabled:opacity-40"
              onClick={() => {
                clear();
                setShowPrompts(false);
              }}
            >
              <RotateCcw size={15} />
            </button>
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit(draft, true);
          }}
          className={styles.question}
        >
          <textarea
            maxLength={400}
            aria-label="向副驾驶提问"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== "Enter" || e.shiftKey || composing(e.nativeEvent)) return;
              e.preventDefault();
              if (!busy) submit(draft, true);
            }}
            placeholder={`问问${name}的走势…`}
            rows={2}
            className="block w-full resize-none bg-transparent text-[13px] leading-5 text-ink1 outline-none placeholder:text-ink2"
          />
          <div className={styles.composeFooter}>
            <button
              type="button"
              onClick={onToggleLock}
              aria-pressed={locked}
              title={locked ? "恢复跟随" : "锁定个股"}
              aria-label={locked ? "恢复跟随" : "锁定个股"}
            >
              {locked ? <PinOff size={13} /> : <Pin size={13} />}
              {locked ? <span className="max-w-[76px] truncate">已锁 · {name}</span> : "锁定个股"}
            </button>
            {draft.length < 360 && (
              <>
                <button
                  type="button"
                  onClick={() => {
                    follow.current = true;
                    onReview();
                  }}
                  disabled={busy}
                  title="盘后复盘"
                  aria-label="盘后复盘"
                >
                  <FileText size={13} />
                  复盘
                </button>
              </>
            )}
            <button
              type="button"
              onClick={start}
              title="带入问题与最近对话"
              aria-label="投研中心"
              disabled={busy}
            >
              <Radar size={13} />
              投研
              <ArrowUpRight size={11} />
            </button>
            {draft.length >= 360 && (
              <span className="font-mono-num ml-auto text-[11px] text-ink2">{draft.length}/400</span>
            )}
            {pending === "diagnose" ? (
              <button type="button" title="停止生成" onClick={onStop} className={styles.send}>
                <Square size={12} fill="currentColor" />
              </button>
            ) : (
              <button
                type="submit"
                title="发送问题（回车发送，Shift + 回车换行）"
                disabled={busy || !draft.trim()}
                className={styles.send}
              >
                <ArrowUp size={18} strokeWidth={2.4} />
              </button>
            )}
          </div>
        </form>
      </div>
    </div>
  );
}
