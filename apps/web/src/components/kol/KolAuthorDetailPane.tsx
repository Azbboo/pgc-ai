"use client";

import { Award, ExternalLink, MessageSquare } from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { fmtPct } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type { KolAuthorDetailPayload, KolAuthorItem, KolReviewItem } from "@/types/terminal";
import { reliabilityStyle, safeHttpUrl, stanceBadge } from "./kolPresentation";

interface KolAuthorDetailPaneProps {
  activeAuthor?: KolAuthorItem;
  detail?: KolAuthorDetailPayload;
  loadingDetail: boolean;
  detailError: boolean;
  inspectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onAskStock?: (symbol: string, name: string, review: string) => void;
}

export function KolAuthorDetailPane({
  activeAuthor,
  detail,
  loadingDetail,
  detailError,
  inspectStock,
  onAskStock,
}: KolAuthorDetailPaneProps) {
  const activeScorecard = detail?.scorecard ?? activeAuthor?.scorecard;

  return (
    <div className="panel-card flex min-h-0 flex-col gap-3 overflow-y-auto p-3 lg:col-span-7">
      {!activeAuthor ? (
        <div className="py-12 text-center text-ink2">选择实盘博主，查看档案与近期点评</div>
      ) : (
        <>
          <div className="space-y-1.5 border-b border-hairline pb-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Award className="h-4 w-4 text-gold" />
                <span className="text-sm font-bold text-ink1">{activeAuthor.display_name}</span>
                <span className="rounded-subtle border border-gold/40 bg-gold/15 px-1.5 py-0.5 text-[10px] font-bold text-gold">
                  {activeAuthor.tier}级 · {activeAuthor.school_tag || "短线派"}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <FollowToggleButton
                  targetType="KOL"
                  targetKey={activeAuthor.author_id}
                  targetName={activeAuthor.display_name}
                  size="xs"
                  followedLabel="已关注选手"
                  unfollowedLabel="关注选手"
                />
                <span
                  className={`rounded-subtle border px-2 py-0.5 text-[11px] font-bold ${reliabilityStyle(
                    activeScorecard?.reliability_tag || "样本积累中"
                  )}`}
                >
                  {activeScorecard?.reliability_tag || "样本积累中"}
                </span>
              </div>
            </div>
            <p className="text-[11px] leading-relaxed text-ink2">
              {activeAuthor.bio || "长期跟踪的高辨识度实战选手。"}
            </p>
            <div className="font-mono-num grid grid-cols-2 gap-2 pt-1 sm:grid-cols-5">
              <div className="rounded-subtle bg-subtle px-2.5 py-1.5">
                <div className="text-[10px] text-ink2">30日验真出手</div>
                <div className="font-bold text-ink1">{activeScorecard?.verified_calls ?? 0} 次</div>
              </div>
              <div className="rounded-subtle bg-subtle px-2.5 py-1.5">
                <div className="text-[10px] text-ink2">次日胜率</div>
                <div className="font-bold text-ink1">
                  {activeScorecard && activeScorecard.verified_calls > 0
                    ? fmtPct(activeScorecard.t1_win_rate, 1, false)
                    : "--"}
                </div>
              </div>
              <div className="rounded-subtle bg-subtle px-2.5 py-1.5">
                <div className="text-[10px] text-ink2">次日均益</div>
                <div
                  className={`font-bold ${
                    (activeScorecard?.t1_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"
                  }`}
                >
                  {activeScorecard && activeScorecard.verified_calls > 0
                    ? fmtPct(activeScorecard.t1_avg_pct)
                    : "--"}
                </div>
              </div>
              <div className="rounded-subtle bg-subtle px-2.5 py-1.5">
                <div className="text-[10px] text-ink2">3日均益</div>
                <div
                  className={`font-bold ${
                    (activeScorecard?.t3_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"
                  }`}
                >
                  {activeScorecard &&
                  activeScorecard.verified_calls > 0 &&
                  activeScorecard.t3_avg_pct != null
                    ? fmtPct(activeScorecard.t3_avg_pct)
                    : "--"}
                </div>
              </div>
              <div className="rounded-subtle bg-subtle px-2.5 py-1.5">
                <div className="text-[10px] text-ink2">大面率（≤-4%）</div>
                <div className="font-bold text-purpleWarn">
                  {activeScorecard && activeScorecard.verified_calls > 0
                    ? fmtPct(activeScorecard.noodle_rate, 1, false)
                    : "--"}
                </div>
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between">
            <span className="font-semibold text-ink1">近期公开提及标的与盘后验真</span>
            <span className="font-mono-num text-[10px] text-ink2">
              {detail?.recent_reviews.length ?? 0} 条记录
            </span>
          </div>

          {loadingDetail ? (
            <div className="py-8 text-center text-ink2">正在加载近期发言记录...</div>
          ) : !detail || detail.recent_reviews.length === 0 ? (
            <div className="rounded-subtle border border-hairline/70 bg-subtle/40 py-8 text-center text-ink2">
              {detailError ? "选手点评暂时无法读取" : "暂未收录该选手近期公开点评"}
            </div>
          ) : (
            <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
              {detail.recent_reviews.map((rev: KolReviewItem) => {
                const sb = stanceBadge(rev.stance);
                const extUrl = safeHttpUrl(rev.source_url);
                return (
                  <div
                    key={rev.review_id}
                    className="space-y-1 rounded-subtle border border-hairline/80 bg-subtle/45 p-2.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() =>
                            inspectStock(rev.symbol, {
                              title: `${activeAuthor.display_name} 近期点评标的`,
                              items: (detail?.recent_reviews ?? []).map((item) => ({
                                symbol: item.symbol,
                                name: item.stock_name || item.symbol,
                              })),
                            })
                          }
                          title="个股走势与情报"
                          className="font-bold text-optic hover:underline"
                        >
                          {rev.stock_name || rev.symbol}
                        </button>
                        <span className="font-mono-num text-[10px] text-ink2">{rev.symbol}</span>
                        <span className={`rounded-subtle border px-1.5 py-0.5 text-[11px] font-bold ${sb.cls}`}>
                          {sb.label}
                        </span>
                      </div>
                      <div className="font-mono-num flex items-center gap-2 text-[10px]">
                        {rev.t1_close_pct !== null && (
                          <span className={rev.t1_close_pct >= 0 ? "text-up" : "text-down"}>
                            次日 {fmtPct(rev.t1_close_pct)}
                          </span>
                        )}
                        {rev.t3_close_pct !== null && (
                          <span className={rev.t3_close_pct >= 0 ? "text-up" : "text-down"}>
                            3日 {fmtPct(rev.t3_close_pct)}
                          </span>
                        )}
                        {onAskStock && (
                          <button
                            type="button"
                            onClick={() =>
                              onAskStock(
                                rev.symbol,
                                rev.stock_name || rev.symbol,
                                `${rev.trade_date} ${activeAuthor.display_name}：${rev.summary_text}`
                              )
                            }
                            className="inline-flex items-center gap-0.5 rounded-subtle border border-optic/40 bg-optic/10 px-1.5 py-0.5 font-sans font-semibold text-optic hover:bg-optic/20"
                          >
                            <MessageSquare className="h-2.5 w-2.5" />
                            问参谋
                          </button>
                        )}
                      </div>
                    </div>
                    <p className="leading-relaxed text-ink1">{rev.summary_text}</p>
                    <div className="flex items-center justify-between gap-2 text-[10px] text-ink2">
                      <span className="font-mono-num">
                        {rev.source_platform} · {rev.published_at || rev.trade_date}
                        {rev.crosscheck_grade ? ` · ${rev.crosscheck_grade}` : ""}
                      </span>
                      {extUrl && (
                        <a
                          href={extUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-0.5 text-optic hover:underline"
                        >
                          查看原帖
                          <ExternalLink className="h-2.5 w-2.5" />
                        </a>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
