"use client";

import { BriefCrossMarketSummary } from "./BriefCrossMarketSummary";
import { readBriefMarkets, stripMarketSections } from "./briefCrossMarket";
import { EmptyState } from "@/components/shared/EmptyState";
import { readable } from "@/components/advisor/advisorTypes";
import { useState } from "react";
import { ArrowLeft, MessageSquare } from "lucide-react";
import { useSheetField } from "@/hooks/useSheetField";
import type { AgentCatalystItem, AgentDailyBriefItem, AgentPickItem } from "@/types/tradingAgent";
import { HistoricalReportCard } from "./HistoricalReportCard";
import { formatBriefSlotLabel, formatIntelText, FormattedWarRoomText, shortCode } from "./warRoomFormat";

type Props = {
  briefs: AgentDailyBriefItem[];
  picks: AgentPickItem[];
  catalysts: AgentCatalystItem[];
  loading: boolean;
  failed: boolean;
  reportJobId?: string | null;
  reportRevision?: string | null;
  onCloseReport?: () => void;
  onInspect: (symbol: string) => void;
  onAsk: (prompt: string) => void;
  onPicks: () => void;
};

function BriefStamp({ brief }: { brief: AgentDailyBriefItem }) {
  const marker = brief.slot_kind.startsWith("POSTMARKET")
    ? "bg-gold"
    : brief.slot_kind.startsWith("AUCTION")
      ? "bg-up"
      : "bg-optic";
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-ink2">
      <time className="font-mono-num">{brief.trade_date}</time>
      <span className="font-mono-num inline-flex items-center gap-1 font-medium text-ink1">
        <span className={"size-1.5 rounded-full " + marker} />
        {formatBriefSlotLabel(brief.slot_kind)}
      </span>
      <span className="rounded-subtle border border-hairline bg-subtle px-1.5 py-0.5">
        {brief.engine_mode?.startsWith("大模型") ? "大模型研判" : "量化规则"}
      </span>
    </span>
  );
}

export function AgentBriefsWorkspace({
  briefs,
  picks,
  catalysts,
  loading,
  failed,
  reportJobId,
  reportRevision,
  onCloseReport,
  onInspect,
  onAsk,
  onPicks,
}: Props) {
  const [selected, setSelected] = useSheetField("agent/brief", "");
  const [directory, setDirectory] = useState(false);
  const timeline = briefs
    .slice()
    .sort(
      (a, b) => b.trade_date.localeCompare(a.trade_date) || (b.created_at || "").localeCompare(a.created_at || "")
    );
  const brief = timeline.find((item) => item.brief_id === selected) ?? timeline[0];

  const reportBanner = reportJobId ? (
    <HistoricalReportCard
      jobId={reportJobId}
      revision={reportRevision}
      onClose={() => onCloseReport?.()}
    />
  ) : null;

  if (!brief)
    return (
      <div className="flex min-h-0 flex-1 flex-col bg-panel">
        {reportBanner}
        <div role="status" className="grid flex-1 place-items-center bg-panel">
          <EmptyState
            title={loading ? "正在读取简报…" : failed ? "暂时无法读取简报" : "暂无盘前/盘后简报"}
            action={loading ? undefined : (
              <button
                type="button"
                className="desk-button"
                onClick={() => onAsk("请总结今日盘面，注明数据日期、市场情绪、主线与风险。")}
              >
                <MessageSquare size={14} /> 去问参谋总结今日盘面
              </button>
            )}
          />
        </div>
      </div>
    );

  const related = picks.filter((p) => p.trade_date === brief.trade_date);
  const themes = catalysts.filter((c) => c.trade_date === brief.trade_date);
  const summary = brief.structured || {};
  const markets = readBriefMarkets(summary);
  const camps = summary.capital_camps_summary as { dominant_summary?: string } | undefined;
  const tail = Object.entries(summary.auction_tail ?? {}).filter(
    ([, n]) => typeof n === "number" && Number.isFinite(n)
  );
  const sections = [
    ["市场判断", summary.market_thesis],
    ["主线剧本", summary.sector_playbook],
    ["观察条件", summary.watch_triggers],
  ];
  const title = formatIntelText(readable(brief.title)) || formatBriefSlotLabel(brief.slot_kind);
  const question =
    "请深挖 " +
    brief.trade_date +
    " " +
    formatBriefSlotLabel(brief.slot_kind) +
    "《" +
    title.slice(0, 80) +
    "》，分开列出证据、风险和需要复核的条件。简报摘录：" +
    readable(brief.summary_md).slice(0, 580);

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      {reportBanner}
      <div className="grid min-h-0 flex-1 grid-cols-1 border-x border-b border-hairline bg-panel lg:grid-cols-12 lg:grid-rows-1 lg:overflow-hidden">
      <aside
        aria-label="简报目录"
        className={
          (directory ? "block" : "hidden") +
          " desk-scroll min-h-0 overflow-y-auto bg-rail/50 lg:col-span-4 lg:block lg:border-r lg:border-hairline"
        }
      >
        {timeline.map((row) => {
          const current = row.brief_id === brief.brief_id;
          return (
            <button
              key={row.brief_id}
              type="button"
              aria-pressed={current}
              className={
                "relative block w-full border-b border-hairline p-4 text-left hover:bg-subtle " +
                (current
                  ? "bg-[var(--control-selected)] before:absolute before:inset-y-0 before:left-0 before:w-0.5 before:bg-optic"
                  : "")
              }
              onClick={() => {
                setSelected(row.brief_id);
                setDirectory(false);
              }}
            >
              <BriefStamp brief={row} />
              <span className="font-mono-num mt-2 line-clamp-2 break-words text-[13px] font-semibold text-ink1">
                {formatIntelText(readable(row.title)) || "每日简报"}
              </span>
            </button>
          );
        })}
      </aside>
      <article
        key={brief.brief_id}
        aria-label="简报正文"
        className={
          (directory ? "hidden" : "block") +
          " desk-scroll min-h-0 min-w-0 overflow-y-auto p-4 [overflow-wrap:anywhere] lg:col-span-8 lg:block lg:px-8 lg:py-6"
        }
      >
        <div className="mx-auto max-w-[76ch]">
          <button className="desk-button mb-4 lg:!hidden" onClick={() => setDirectory(true)}>
            <ArrowLeft size={14} /> 简报目录
          </button>
          <header className="mb-5 space-y-3 border-b border-hairline pb-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <BriefStamp brief={brief} />
              <button className="desk-button" onClick={() => onAsk(question)}>
                <MessageSquare size={14} /> 问参谋深挖这份简报
              </button>
            </div>
            <h2 className="font-mono-num text-lg font-semibold leading-snug text-ink1">{title}</h2>
            {summary.degraded === true && (
              <p className="border-l-2 border-gold pl-2 text-xs text-ink1">未取得完整研判，当前展示已核验数据。</p>
            )}
            <div className="font-mono-num space-y-1 text-xs leading-5 text-ink1">
              {camps?.dominant_summary && <p>阵营动向 · {readable(camps.dominant_summary)}</p>}
              {!!tail.length && <p>竞价尾段 · {tail.map(([k, n]) => readable(k) + " " + n + " 只").join("，")}</p>}
              {sections.map(
                ([label, content]) =>
                  readable(content) && (
                    <p key={String(label)}>
                      <strong>{String(label)} · </strong>
                      {readable(content)}
                    </p>
                  )
              )}
            </div>
          </header>
          <BriefCrossMarketSummary summary={markets} tradeDate={brief.trade_date} />
          <div className="font-mono-num tabular-nums [&>div]:space-y-3 [&>div]:text-sm [&>div]:leading-7 [&>div>div.font-bold]:text-[15px]">
            <FormattedWarRoomText
              text={
                stripMarketSections(readable(brief.summary_md), markets)
                  .replace("### " + title, "")
                  .replace(summary.market_thesis ? readable(summary.brief_summary) : "", "")
                  .trim() || (summary.market_thesis || markets.domestic || markets.overseas.length ? "" : "这份简报暂无正文。")
              }
            />
          </div>
          {(related.length > 0 || themes.length > 0) && (
            <footer className="mt-6 flex flex-wrap items-center gap-2 border-t border-hairline pt-4 text-xs text-ink2">
              <button className="desk-button !rounded-full" onClick={onPicks}>
                今日精选 →
              </button>
              {themes.slice(0, 2).map((c) => (
                <span key={c.catalyst_id} className="max-w-full truncate">
                  {formatIntelText(readable(c.title))}
                </span>
              ))}
              {related.slice(0, 6).map((p) => (
                <button key={p.pick_id} className="desk-button !rounded-full" onClick={() => onInspect(p.symbol)}>
                  {p.name || shortCode(p.symbol)}
                </button>
              ))}
            </footer>
          )}
        </div>
      </article>
      </div>
    </div>
  );
}
