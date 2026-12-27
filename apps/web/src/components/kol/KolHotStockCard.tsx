"use client";

import {
  AlertTriangle,
  CandlestickChart,
  ChevronDown,
  ChevronUp,
  Crosshair,
  ExternalLink,
  MessageSquare,
  Plus,
  Star,
} from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type { KolHotStockItem } from "@/types/terminal";
import { StanceDistributionBar } from "./KolDirectionRankings";
import { safeHttpUrl, stanceBadge } from "./kolPresentation";

function tierBadgeClass(tier: string) {
  if (tier === "S") return "border-gold/50 bg-gold/15 text-gold";
  if (tier === "A") return "border-optic/50 bg-optic/15 text-optic";
  return "border-hairline bg-subtle text-ink2";
}

interface KolHotStockCardProps {
  stock: KolHotStockItem;
  isExpanded: boolean;
  inWatch: boolean;
  inPlan: boolean;
  hiddenPlan: boolean;
  addingWatch: boolean;
  stocksQueue: QuickViewQueueContext;
  onInspectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onInspectAuthor: (authorId: string) => void;
  onToggleExpand: () => void;
  onAddWatchlist: () => void;
  onAddPlan: () => void;
  onDeduce: () => void;
  onAskStock?: (symbol: string, name: string, review: string) => void;
}

export function KolHotStockCard({
  stock: st,
  isExpanded,
  inWatch,
  inPlan,
  hiddenPlan,
  addingWatch,
  stocksQueue,
  onInspectStock,
  onInspectAuthor,
  onToggleExpand,
  onAddWatchlist,
  onAddPlan,
  onDeduce,
  onAskStock,
}: KolHotStockCardProps) {
  const buildAskSummary = () => {
    const excerpts = st.reviews
      .slice(0, 3)
      .map((r) => `${r.trade_date} ${r.author_name}(${stanceBadge(r.stance).label}): ${r.summary_text}`)
      .join("\n");
    return (
      excerpts ||
      `${st.stock_name}（${st.symbol}）近窗口 ${st.unique_authors} 位选手 ${st.mention_count} 条点评，主线方向：${st.primary_direction}。`
    );
  };

  return (
    <div className="rounded-subtle border border-hairline bg-subtle/35 p-2.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono-num inline-flex h-5 w-5 items-center justify-center rounded-subtle bg-panel text-[11px] font-bold text-ink1">
              {st.rank}
            </span>
            <button
              type="button"
              data-preview-symbol={st.symbol}
              onClick={() => onInspectStock(st.symbol, stocksQueue)}
              title="个股走势与情报"
              className="text-[13px] font-bold text-ink1 hover:text-optic hover:underline"
            >
              {st.stock_name}
            </button>
            <span className="font-mono-num text-[11px] text-ink2">{st.symbol}</span>
            {st.latest_close > 0 && (
              <span className="font-mono-num text-[11px] text-ink1">
                {fmtPrice(st.latest_close)}{" "}
                <b className={st.pct_chg >= 0 ? "text-up" : "text-down"}>
                  {fmtPct(st.pct_chg)}
                </b>
              </span>
            )}
            {st.consec_boards >= 2 && (
              <span className="font-mono-num rounded-subtle border border-up/50 bg-up/15 px-1 py-0.5 text-[11px] font-bold text-up">
                {st.consec_boards}板
              </span>
            )}
            <span className="rounded-subtle border border-optic/40 bg-optic/10 px-1.5 py-0.5 text-[10px] text-optic">
              {st.primary_direction}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-ink2">
            <span className="font-mono-num font-semibold text-gold">
              热度 {fmtPrice(st.consensus_score, 1)}
            </span>
            <span>·</span>
            <span className="font-mono-num">
              {st.unique_authors} 选手（S·A {st.sa_author_count}）· {st.mention_count} 评
            </span>
            {st.risk_flags.map((rf) => (
              <span
                key={rf}
                className="inline-flex items-center gap-0.5 rounded-subtle border border-purpleWarn/50 bg-purpleWarn/15 px-1.5 py-0.5 text-[11px] font-semibold text-purpleWarn"
              >
                <AlertTriangle className="h-2.5 w-2.5" />
                {rf}
              </span>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1 text-[11px]">
          <button
            type="button"
            data-preview-symbol={st.symbol}
            onClick={() => onInspectStock(st.symbol, stocksQueue)}
            className="inline-flex items-center gap-1 rounded-subtle border border-optic/50 bg-optic/10 px-2 py-1 font-semibold text-optic hover:bg-optic/20"
            title="查看K线与个股详情"
          >
            <CandlestickChart className="h-3 w-3" />
            详情
          </button>
          <FollowToggleButton
            targetType="STOCK"
            targetKey={st.symbol}
            targetName={st.stock_name}
            size="xs"
          />
          {onAskStock && (
            <button
              type="button"
              data-testid="kol-stock-ask-btn"
              data-stock-symbol={st.symbol}
              onClick={() => onAskStock(st.symbol, st.stock_name, buildAskSummary())}
              className="inline-flex items-center gap-1 rounded-subtle bg-optic px-2 py-1 font-semibold text-[var(--control-ink)] hover:brightness-105"
              title="结合量价与实盘点评向参谋提问"
            >
              <MessageSquare className="h-3 w-3" />
              问参谋
            </button>
          )}
          {!hiddenPlan && (
            <button
              type="button"
              onClick={onAddPlan}
              className={`inline-flex items-center gap-0.5 rounded-subtle border px-2 py-1 font-semibold ${
                inPlan
                  ? "border-gold/50 bg-gold/15 text-gold"
                  : "border-hairline bg-panel text-ink1 hover:border-optic hover:text-optic"
              }`}
              title="加入今日/明日交易预案"
            >
              {inPlan ? "已在计划" : "+计划"}
            </button>
          )}
          <button
            type="button"
            onClick={onDeduce}
            className="inline-flex items-center gap-0.5 rounded-subtle border border-hairline bg-panel px-2 py-1 text-ink1 hover:border-optic hover:text-optic"
            title="跳转复盘推演工作台"
          >
            <Crosshair className="h-3 w-3" />
            推演
          </button>
          <button
            type="button"
            onClick={onToggleExpand}
            className="inline-flex items-center gap-1 rounded-subtle border border-hairline bg-panel px-2 py-1 text-ink1 hover:border-optic/60"
          >
            原评 <span className="font-mono-num">({st.reviews.length})</span>
            {isExpanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </button>
          <button
            type="button"
            disabled={addingWatch}
            onClick={onAddWatchlist}
            className={`inline-flex items-center gap-1 rounded-subtle border px-2 py-1 font-semibold ${
              inWatch
                ? "border-gold/50 bg-gold/15 text-gold"
                : "border-hairline bg-panel text-ink1 hover:border-gold/60 hover:text-gold"
            }`}
          >
            {inWatch ? (
              <>
                <Star className="h-3 w-3 fill-current" />
                已自选
              </>
            ) : (
              <>
                <Plus className="h-3 w-3" />
                加自选
              </>
            )}
          </button>
        </div>
      </div>

      {/* Stance bar & Top Authors */}
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1">
          {st.top_authors.map((a, idx) => {
            const sm = stanceBadge(a.stance);
            return (
              <button
                key={`${a.author_name}-${idx}`}
                type="button"
                disabled={!a.author_id}
                onClick={() => a.author_id && onInspectAuthor(a.author_id)}
                className={`inline-flex items-center gap-1 rounded-subtle border px-1.5 py-0.5 text-[10px] ${tierBadgeClass(
                  a.tier
                )} ${a.author_id ? "cursor-pointer hover:opacity-85" : "cursor-default"}`}
                title={a.author_id ? "选手战绩与点评" : a.author_name}
              >
                <span className="font-mono-num font-bold">{a.tier}</span>
                <span>{a.author_name}</span>
                <span className={`rounded-subtle px-1 text-[11px] ${sm.cls}`}>{sm.label}</span>
                {a.reliability_tag === "反向明灯" && (
                  <span className="text-purpleWarn">·明灯</span>
                )}
              </button>
            );
          })}
        </div>
        <StanceDistributionBar counts={st.stance_counts} />
      </div>

      {/* Expanded Excerpts */}
      {isExpanded && (
        <div className="mt-2.5 space-y-1.5 border-t border-hairline pt-2">
          {st.reviews.map((rv) => {
            const sm = stanceBadge(rv.stance);
            const extUrl = safeHttpUrl(rv.source_url);
            return (
              <div
                key={rv.review_id}
                className="rounded-subtle border border-hairline/70 bg-panel/70 p-2 text-[11px]"
              >
                <div className="flex flex-wrap items-center justify-between gap-1.5">
                  <div className="flex items-center gap-1.5">
                    <span className={`rounded-subtle border px-1 py-0.5 text-[11px] font-bold ${sm.cls}`}>
                      {sm.label}
                    </span>
                    <span className="font-semibold text-ink1">
                      {rv.author_tier} · {rv.author_name}
                    </span>
                    <span className="rounded-subtle bg-subtle px-1 py-0.5 text-[11px] text-ink2">
                      {rv.source_platform}
                    </span>
                  </div>
                  <div className="flex items-center gap-2 text-[10px] text-ink2">
                    <span className="font-mono-num">{rv.published_at || rv.trade_date}</span>
                    {extUrl && (
                      <a
                        href={extUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-0.5 text-optic hover:underline"
                      >
                        原帖
                        <ExternalLink className="h-2.5 w-2.5" />
                      </a>
                    )}
                  </div>
                </div>
                <p className="mt-1 leading-relaxed text-ink1/90">{rv.summary_text}</p>
                {(rv.key_levels_text || rv.crosscheck_grade) && (
                  <div className="mt-1 flex flex-wrap gap-2 text-[10px]">
                    {rv.key_levels_text && (
                      <span className="text-gold">关键位：{rv.key_levels_text}</span>
                    )}
                    {rv.crosscheck_grade && (
                      <span className="text-purpleWarn">
                        盘面校验：{rv.crosscheck_grade}
                        {rv.crosscheck_note ? `（${rv.crosscheck_note}）` : ""}
                      </span>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
