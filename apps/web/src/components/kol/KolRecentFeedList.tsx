"use client";

import { ExternalLink, MessageSquareQuote } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { KolReviewItem, KolReviewStance } from "@/types/terminal";

function stanceBadge(stance: KolReviewStance) {
  if (stance === "BULL") return { label: "看多", cls: "border-up/50 bg-up/15 text-up" };
  if (stance === "PULLBACK") return { label: "低吸", cls: "border-gold/50 bg-gold/15 text-gold" };
  if (stance === "BEAR") return { label: "避险", cls: "border-down/50 bg-down/15 text-down" };
  return { label: "分歧", cls: "border-hairline bg-subtle text-ink2" };
}

function tierBadge(tier: string) {
  if (tier === "S") return { label: "S级一线", cls: "border-up/50 bg-up/15 text-up" };
  if (tier === "A") return { label: "A级核心", cls: "border-gold/50 bg-gold/15 text-gold" };
  return { label: "社区精华", cls: "border-hairline bg-subtle text-ink2" };
}

function safeHttpUrl(url: string): string | null {
  const clean = String(url || "").trim();
  return clean.startsWith("https://") || clean.startsWith("http://") ? clean : null;
}

export function KolRecentFeedList({
  reviews,
  loading,
  onSelectStock,
}: {
  reviews: KolReviewItem[];
  loading: boolean;
  onSelectStock: (symbol: string) => void;
}) {
  if (loading) {
    return (
      <div className="panel-card py-12 text-center text-xs text-ink2">
        正在汇总最新全网社区精选与知名选手点评...
      </div>
    );
  }
  if (reviews.length === 0) {
    return (
      <div className="panel-card py-12 text-center text-xs text-ink2">
        暂未收录公开个股点评，请点击管理员同步或直接在个股右侧「龙虎舆情」卡片点击「拉取/速评」。
      </div>
    );
  }

  return (
    <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
      {reviews.map((rev) => {
        const sb = stanceBadge(rev.stance);
        const tb = tierBadge(rev.author_tier);
        const extUrl = safeHttpUrl(rev.source_url);
        return (
          <div
            key={rev.review_id}
            className="panel-card flex flex-col justify-between gap-2 p-3 text-xs"
          >
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => onSelectStock(rev.symbol)}
                    className="font-bold text-optic hover:underline"
                  >
                    {rev.stock_name || rev.symbol}
                  </button>
                  <span className="font-mono-num text-[10px] text-ink2">{rev.symbol}</span>
                  <span className={`rounded border px-1.5 py-0.5 text-[9.5px] font-bold ${sb.cls}`}>
                    {sb.label}
                  </span>
                </div>
                <div className="flex items-center gap-1">
                  <span className={`rounded border px-1.5 py-0.5 text-[9.5px] font-bold ${tb.cls}`}>
                    {tb.label}
                  </span>
                  <span className="font-semibold text-ink1">{rev.author_name}</span>
                </div>
              </div>

              <p className="leading-relaxed text-ink1">{rev.summary_text}</p>

              {(rev.key_levels_text || rev.crosscheck_note) && (
                <div className="space-y-0.5 text-[10.5px]">
                  {rev.key_levels_text && (
                    <div className="font-mono-num text-gold">关键锚定：{rev.key_levels_text}</div>
                  )}
                  {rev.crosscheck_note && <div className="text-ink2">{rev.crosscheck_note}</div>}
                </div>
              )}
            </div>

            <div className="flex items-center justify-between gap-2 border-t border-hairline/70 pt-1.5 text-[10px] text-ink2">
              <span className="font-mono-num flex items-center gap-1">
                <MessageSquareQuote className="h-3 w-3 text-gold" />
                {rev.source_platform} · {rev.published_at || rev.trade_date}
                {rev.t1_close_pct !== null && (
                  <b className={`ml-1 ${rev.t1_close_pct >= 0 ? "text-up" : "text-down"}`}>
                    次日 {fmtPct(rev.t1_close_pct)}
                  </b>
                )}
              </span>
              {extUrl && (
                <a
                  href={extUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex shrink-0 items-center gap-0.5 text-optic hover:underline"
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
  );
}
