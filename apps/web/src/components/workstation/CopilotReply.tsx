"use client";

import { ChanAnchorBar } from "@/components/advisor/ChanAnchorBar";
import { AdvisorThinkingBlock } from "@/components/advisor/AdvisorThinkingBlock";
import { AdvisorActionCards } from "@/components/advisor/AdvisorActionCards";
import { AdvisorDebateCards } from "@/components/advisor/AdvisorDebateCards";
import { AdvisorDegradedBanner } from "@/components/advisor/AdvisorDegradedBanner";
import { displayModelLabel, readable } from "@/components/advisor/advisorTypes";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { BookMarked, Check, Copy } from "lucide-react";
import { draftKey } from "@/components/research/notebookModel";
import { CopilotSpark, PulseOrb } from "@/components/shared/CopilotPulse";
import { useResearchDrafts } from "@/stores/researchDrafts";
import { copyTextSafe, fmtPrice } from "@/lib/formatters";
import { AdvisorFallbackNotice } from "@/components/advisor/AdvisorFallbackNotice";
import { canReference } from "@/lib/researchSource";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AgentChatMessage } from "@/types/terminal";
import { extractTacticalFromText } from "./tacticalExtractor";
import { TacticalLaunch } from "./TacticalLaunch";
import styles from "./CopilotConversation.module.css";

export function FormattedAgentText({ text }: { text: string }) {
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

function ArchiveReply({ msg }: { msg: AgentChatMessage & { symbol: string } }) {
  const href = "/research?" + new URLSearchParams({ symbol: msg.symbol, cycle: "general", tab: "compose" });
  return (
    <Link
      href={href}
      prefetch={false}
      className="ml-auto inline-flex items-center gap-1 hover:text-optic"
      title="引用到综合研究草稿，核对后保存"
      onClick={(event) => {
        const drafts = useResearchDrafts.getState();
        const key = draftKey(msg.symbol, "general");
        const previous = drafts.bySymbol[key]?.evidence || "";
        const excerpt = "副驾驶观点 · " + msg.ts + "（待核验）\n" + readable(msg.content);
        if (previous.includes(excerpt)) return;
        const evidence = [previous, excerpt].filter(Boolean).join("\n");
        if (evidence.length > 2000) {
          event.preventDefault();
          useTerminalStore.getState().pushToast({ title: "引用超过 2000 字，请复制后摘录重点", tone: "warn" });
          return;
        }
        drafts.update(key, { evidence });
      }}
    >
      <BookMarked size={13} />
      存入研究档案
    </Link>
  );
}

export function Reply({
  msg,
  source,
  inProgress,
  latest,
  livePrice,
  name,
  retry,
  busy,
}: {
  retry?: () => void;
  busy?: boolean;
  msg: AgentChatMessage;
  source: string;
  inProgress: boolean;
  latest: boolean;
  livePrice?: number | null;
  name: string;
}) {
  const privacy = useTerminalStore(s => s.privacyMode);
  const hidden = useTerminalStore((s) => s.hideSymbols || s.hideResearch || s.privacyMode);
  const [copied, setCopied] = useState(false);
  const ready =
    !msg.degraded &&
    !hidden &&
    !inProgress &&
    msg.role === "assistant" &&
    !!msg.symbol &&
    !("streaming" in msg && msg.streaming);
  const extracted = useMemo(
    () =>
      ready && msg.allowNewBuy !== false && !msg.actionCards?.some((c) => c.type === "tactical_band")
        ? extractTacticalFromText(msg.content, livePrice)
        : null,
    [ready, msg.content, livePrice, msg.actionCards, msg.allowNewBuy]
  );
  const pushToast = useTerminalStore((s) => s.pushToast);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1800);
    return () => window.clearTimeout(timer);
  }, [copied]);

  if (privacy || (hidden && (msg.symbol || msg.chanMeta || msg.chartAnchors?.length ||
      msg.actionCards?.some(card => card.symbol)))) {
    return <p className="text-xs text-ink2">隐私保护已开启，个股研判已隐藏</p>;
  }
  const handleCopy = async () => {
    if (await copyTextSafe(readable(msg.content))) setCopied(true);
    else pushToast({ title: "复制失败，请手动选中文本", tone: "warn" });
  };

  return (
    <article
      className={latest ? "border-l-2 border-l-optic pl-2.5" : "pl-3"}
      data-no-study={!msg.symbol || !canReference(msg) || inProgress ? "" : undefined}
    >
      <div className="mb-2 flex flex-wrap items-center gap-1.5 text-xs text-ink2">
        {inProgress ? <PulseOrb busy /> : <CopilotSpark />}
        <strong className="text-ink1">{msg.agent}</strong>
        {!msg.symbol && <span>全市场复盘</span>}
        {msg.symbol && <span className="font-mono-num">{msg.symbol.split(".")[0]}</span>}
        <span className="font-mono-num ml-auto">{msg.ts}</span>
      </div>
      <AdvisorThinkingBlock
        state={{
          ...msg,
          statusLabel: msg.statusLabel || (msg.symbol ? "正在读取 " + name + " 量价、均线与主线结构…" : ""),
        }}
        busy={inProgress}
      />
      <AdvisorDebateCards state={msg} />
      <AdvisorFallbackNotice state={msg} />
      {msg.degraded && <AdvisorDegradedBanner info={msg.degraded} retry={() => retry?.()} disabled={busy} />}
      {!msg.degraded && msg.content && (
        <div className={inProgress ? styles.streaming : undefined}>
          <FormattedAgentText text={readable(msg.content)} />
        </div>
      )}
      {!inProgress && !msg.degraded && (
        <>
          {ready && msg.chanMeta && msg.chanMeta.symbol === msg.symbol &&
            <ChanAnchorBar anchors={msg.chartAnchors} meta={msg.chanMeta} />}
          {extracted && msg.symbol && (
            <section className="my-2 space-y-2 rounded-md border border-optic/30 bg-optic/5 p-2 shadow-sm">
              <dl className="flex flex-wrap justify-between gap-1 text-[11px] text-ink2">
                <div>
                  <dt>入场</dt>
                  <dd className="font-mono-num text-ink1">
                    {fmtPrice(extracted.low)}–{fmtPrice(extracted.high)}
                  </dd>
                </div>
                <div>
                  <dt>防守</dt>
                  <dd className="font-mono-num text-gold">{fmtPrice(extracted.stop)}</dd>
                </div>
                <div>
                  <dt>目标</dt>
                  <dd className="font-mono-num text-ink1">{fmtPrice(extracted.target)}</dd>
                </div>
              </dl>
              <TacticalLaunch symbol={msg.symbol} sourceLabel="副驾驶点位" levels={extracted} />
            </section>
          )}
          {canReference(msg) && <AdvisorActionCards state={msg} turnId={msg.id} here />}
          <footer className="mt-2 flex flex-wrap items-center gap-x-2 text-[11px] text-ink2">
            <span>{source}</span>
            {msg.modelLabel && <span className="max-w-full truncate">{displayModelLabel(msg.modelLabel)}</span>}
            {ready && msg.symbol && canReference(msg) && <ArchiveReply msg={{ ...msg, symbol: msg.symbol }} />}
            <button
              type="button"
              onClick={handleCopy}
              title="复制回答"
              className="flex items-center gap-1 rounded px-1 py-1 hover:bg-subtle hover:text-ink1"
            >
              {copied ? <Check size={13} className="text-statusSuccess" /> : <Copy size={13} />}
              {copied ? "已复制" : "复制"}
            </button>
          </footer>
        </>
      )}
    </article>
  );
}
