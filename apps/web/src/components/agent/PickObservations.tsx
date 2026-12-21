"use client";

import { useMemo } from "react";
import { ArrowUpRight, FileSearch } from "lucide-react";
import { useKlineQuery } from "@/hooks/useMarketQueries";
import { observedHistory } from "./observedHistory";
import type { AgentPickItem, StockAgentVerdictPayload } from "@/types/tradingAgent";
import { ResearchHistory } from "./ResearchHistory";
import { formatIntelText } from "./warRoomFormat";
import { stamp } from "./proposalDisplay";

export function PickObservations({
  pick,
  verdict,
}: {
  pick: AgentPickItem;
  verdict: StockAgentVerdictPayload | null;
}) {
  const quotes = useKlineQuery(pick.symbol, "day", "1y", "none");
  const reading = useMemo(
    () => observedHistory(pick, quotes.data, verdict?.run_kind),
    [pick, quotes.data, verdict?.run_kind]
  );
  if (!reading || reading.days.length < 2) {
    if (quotes.isFetching) return <div className="h-3 rounded-subtle bg-subtle" aria-hidden />;
    if (!quotes.isError) return null;
    return (
      <button type="button" className="desk-button" onClick={() => void quotes.refetch()}>
        日线读取失败，重试
      </button>
    );
  }
  return (
    <section className="space-y-1.5">
      <header className="flex flex-wrap items-center justify-between gap-1 text-xs text-ink2">
        <strong className="font-medium text-ink1">
          {reading.day.iso === pick.trade_date ? "入选当日" : "入选前"} · {reading.headline}
        </strong>
        <span className="font-mono-num">
          {reading.day.iso} · {reading.adjustment}
        </span>
      </header>
      <ResearchHistory reading={reading} />
    </section>
  );
}

export function PickSources({ verdict }: { verdict: StockAgentVerdictPayload | null }) {
  if (!verdict?.catalyst) return null;
  return (
    <section className="space-y-2 rounded-card bg-panel p-4 text-xs text-ink2">
      <h3 className="flex flex-wrap items-center gap-1.5 text-ink1">
        <FileSearch className="text-optic" size={15} />
        当时可查的资料
      </h3>
      {!verdict.evidence_items.length && <p>这次研判没有可直接查阅的原始资料。</p>}
      {verdict.evidence_items.map((item) => {
        const title = formatIntelText(item.title);
        return (
          <article key={item.item_id} className="space-y-1 rounded-card bg-subtle/70 px-3 py-2.5">
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              {item.source_name}
              <time className="font-mono-num">
                {item.published_at ? stamp(item.published_at) : "发布时间待核"}
              </time>
            </div>
            {/^https?:\/\/[^\s/]+/i.test(item.url || "") ? (
              <a
                href={item.url}
                rel="noopener noreferrer"
                target="_blank"
                className="block text-optic hover:underline"
              >
                {title} <ArrowUpRight size={14} className="inline" />
              </a>
            ) : (
              <p className="text-ink1">{title}</p>
            )}
            {item.summary && item.summary !== item.title && (
              <p className="leading-5">{formatIntelText(item.summary)}</p>
            )}
          </article>
        );
      })}
    </section>
  );
}
