"use client";

import {
  CandlestickChart,
  ExternalLink,
  Flame,
  MessageSquare,
  MessageSquareQuote,
  Star,
} from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { fmtPct } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { MiniStanceBar } from "./MiniStanceBar";
import { formatShortReviewTime, type GroupedStockReviews } from "./kolFeedHelpers";
import { reliabilityStyle, safeHttpUrl, stanceBadge } from "./kolPresentation";

interface KolRecentStockDetailProps {
  activeGroup: GroupedStockReviews | null;
  feedStockQueue: QuickViewQueueContext;
  inWatch: boolean;
  adding: boolean;
  onInspectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onSelectStock: (symbol: string) => void;
  onInspectAuthor?: (authorId: string) => void;
  onAddWatchlist: (symbol: string, stockName: string) => void;
  onAskStock?: (symbol: string, stockName: string, review: string) => void;
}

export function KolRecentStockDetail({
  activeGroup,
  feedStockQueue,
  inWatch,
  adding,
  onInspectStock,
  onSelectStock,
  onInspectAuthor,
  onAddWatchlist,
  onAskStock,
}: KolRecentStockDetailProps) {
  return (
    <section className="panel-card flex min-h-0 flex-col overflow-hidden p-3 lg:col-span-7">
      {activeGroup && (
        <>
          <div className="shrink-0 space-y-2 border-b border-hairline pb-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  data-preview-symbol={activeGroup.symbol}
                  data-stock-name={activeGroup.stockName}
                  onClick={() => onInspectStock(activeGroup.symbol, feedStockQueue)}
                  title="个股走势与情报"
                  className="text-base font-bold text-ink1 hover:text-optic hover:underline"
                >
                  {activeGroup.stockName}
                </button>
                <span className="font-mono-num text-xs text-ink2">{activeGroup.symbol}</span>
                <span className="font-mono-num rounded-subtle bg-subtle px-2 py-0.5 text-[11px] text-ink1">
                  {activeGroup.uniqueAuthors.length} 位真人选手 · {activeGroup.reviews.length} 条点评
                </span>
                {activeGroup.hasHotRankBadge && (
                  <span
                    title={activeGroup.hotRankNote || "命中实时人气热榜"}
                    className="inline-flex items-center gap-1 rounded-subtle border border-up/45 bg-up/15 px-2 py-0.5 text-[11px] font-semibold text-up"
                  >
                    <Flame className="h-3 w-3" />
                    人气上榜
                  </span>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  data-preview-symbol={activeGroup.symbol}
                  data-stock-name={activeGroup.stockName}
                  onClick={() => onInspectStock(activeGroup.symbol, feedStockQueue)}
                  className="inline-flex items-center gap-1 rounded-subtle border border-optic/45 bg-optic/10 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                >
                  <CandlestickChart className="h-3.5 w-3.5" />
                  个股详情
                </button>
                <FollowToggleButton
                  targetType="STOCK"
                  targetKey={activeGroup.symbol}
                  targetName={activeGroup.stockName}
                  size="xs"
                />
                <button
                  type="button"
                  data-preview-symbol={activeGroup.symbol}
                  data-stock-name={activeGroup.stockName}
                  onClick={() => onSelectStock(activeGroup.symbol)}
                  className="hidden items-center gap-1 rounded-subtle border border-hairline bg-subtle px-2 py-1 text-[11px] font-semibold text-ink2 hover:border-optic hover:text-ink1 xl:inline-flex"
                >
                  看K线
                </button>
                <button
                  type="button"
                  disabled={adding}
                  onClick={() => onAddWatchlist(activeGroup.symbol, activeGroup.stockName)}
                  className={`inline-flex items-center gap-1 rounded-subtle border px-2.5 py-1 text-[11px] font-semibold ${
                    inWatch
                      ? "border-gold/50 bg-gold/15 text-gold"
                      : "border-hairline bg-subtle text-ink1 hover:border-gold"
                  }`}
                >
                  <Star className="h-3.5 w-3.5 text-gold" />
                  {inWatch ? "已自选" : "加自选"}
                </button>
                {onAskStock && (
                  <button
                    type="button"
                    onClick={() =>
                      onAskStock(
                        activeGroup.symbol,
                        activeGroup.stockName,
                        activeGroup.reviews
                          .slice(0, 3)
                          .map((r) => [r.trade_date, r.author_name, r.summary_text].join(" "))
                          .join("\n")
                      )
                    }
                    className="inline-flex items-center gap-1 rounded-subtle bg-optic px-2.5 py-1 text-[11px] font-bold text-[var(--control-ink)] hover:opacity-90"
                  >
                    <MessageSquare className="h-3.5 w-3.5" />
                    问参谋
                  </button>
                )}
              </div>
            </div>

            <MiniStanceBar counts={activeGroup.stanceCounts} />
          </div>

          <div className="mt-3 min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1">
            {activeGroup.reviews.map((rev) => {
              const sb = stanceBadge(rev.stance);
              const extUrl = safeHttpUrl(rev.source_url);
              const sc = rev.scorecard;
              const relTag = sc?.reliability_tag || "";
              return (
                <article
                  key={rev.review_id}
                  className="space-y-2 rounded-subtle border border-hairline/80 bg-subtle/40 p-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {rev.author_id && onInspectAuthor ? (
                        <button
                          type="button"
                          onClick={() => onInspectAuthor(rev.author_id!)}
                          className="text-[13px] font-bold text-optic hover:underline"
                          title="选手近 30 日胜率档案"
                        >
                          {rev.author_name}
                        </button>
                      ) : (
                        <span className="text-[13px] font-bold text-ink1">{rev.author_name}</span>
                      )}
                      <span className={`rounded-subtle border px-1.5 py-0.5 text-[10px] font-bold ${sb.cls}`}>
                        {sb.label}
                      </span>
                      <FollowToggleButton
                        targetType="KOL"
                        targetKey={rev.author_id || rev.author_name}
                        targetName={rev.author_name}
                        size="xs"
                        className="!py-0.5 !px-1.5 !text-[10px]"
                      />
                      {sc && sc.verified_calls > 0 && (
                        <span
                          className={`font-mono-num rounded-subtle border px-1.5 py-0.5 text-[10px] font-semibold ${reliabilityStyle(
                            relTag
                          )}`}
                        >
                          {relTag} · 胜率 {fmtPct(sc.t1_win_rate, 0, false)}
                        </span>
                      )}
                    </div>

                    <span className="font-mono-num flex items-center gap-1 text-[11px] text-ink2">
                      <MessageSquareQuote className="h-3 w-3 text-gold" />
                      {rev.source_platform} · {formatShortReviewTime(rev.published_at, rev.trade_date)}
                    </span>
                  </div>

                  <p className="text-xs leading-relaxed text-ink1">{rev.summary_text}</p>

                  {(rev.key_levels_text || rev.crosscheck_note) && (
                    <div className="space-y-0.5 text-[11px]">
                      {rev.key_levels_text && (
                        <div className="font-mono-num text-gold">关键锚定：{rev.key_levels_text}</div>
                      )}
                      {rev.crosscheck_note && <div className="text-ink2">{rev.crosscheck_note}</div>}
                    </div>
                  )}

                  <div className="flex items-center justify-between gap-2 border-t border-hairline/60 pt-1.5 text-[11px] text-ink2">
                    <div className="font-mono-num flex items-center gap-3">
                      {rev.t1_close_pct !== null ? (
                        <span className={`font-semibold ${rev.t1_close_pct >= 0 ? "text-up" : "text-down"}`}>
                          次日 {fmtPct(rev.t1_close_pct)}
                        </span>
                      ) : (
                        <span>待次日收盘验真</span>
                      )}
                      {rev.t3_close_pct !== null && (
                        <span className={`font-semibold ${rev.t3_close_pct >= 0 ? "text-up" : "text-down"}`}>
                          3日 {fmtPct(rev.t3_close_pct)}
                        </span>
                      )}
                    </div>

                    {extUrl && (
                      <a
                        href={extUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex shrink-0 items-center gap-0.5 text-optic hover:underline"
                      >
                        查看原帖
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}
