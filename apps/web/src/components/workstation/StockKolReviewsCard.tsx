"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ExternalLink, MessageSquareQuote, RefreshCw, Sparkles } from "lucide-react";
import { InfoTip } from "@/components/shared/InfoTip";
import { EmptyState } from "@/components/shared/EmptyState";
import { kolApi } from "@/lib/kolApi";
import { ApiError } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  KolAuthorTier,
  KolReviewItem,
  KolReviewStance,
  StockKolReviewsPayload,
} from "@/types/terminal";

function tierBadgeMeta(tier: KolAuthorTier, isAi: boolean) {
  if (isAi || tier === "AI") {
    return { label: "AI 推演", cls: "border-optic/45 bg-optic/15 text-optic" };
  }
  if (tier === "S") {
    return { label: "一线选手", cls: "border-up/50 bg-up/15 text-up" };
  }
  if (tier === "A") {
    return { label: "核心选手", cls: "border-gold/50 bg-gold/15 text-gold" };
  }
  return { label: "社区精华", cls: "border-hairline bg-subtle text-ink2" };
}

function stanceMeta(stance: KolReviewStance) {
  if (stance === "BULL") {
    return { label: "看多", cls: "border-up/50 bg-up/15 text-up" };
  }
  if (stance === "PULLBACK") {
    return { label: "低吸", cls: "border-gold/50 bg-gold/15 text-gold" };
  }
  if (stance === "BEAR") {
    return { label: "避险", cls: "border-down/50 bg-down/15 text-down" };
  }
  return { label: "分歧", cls: "border-hairline bg-subtle text-ink2" };
}

function reliabilityCls(tag: string) {
  if (tag === "反向明灯") return "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn";
  if (tag === "实盘强手") return "border-up/45 bg-up/15 text-up";
  if (tag === "稳健观察") return "border-gold/45 bg-gold/15 text-gold";
  return "border-hairline bg-subtle text-ink2";
}

function crosscheckCls(grade: string) {
  if (grade === "共振关注") return "border-up/40 bg-up/15 text-up";
  if (grade === "一致防坑" || grade === "高位回避") {
    return "border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn";
  }
  if (grade === "谨慎回避") return "border-down/40 bg-down/15 text-down";
  return "border-gold/40 bg-gold/15 text-gold";
}

function safeExternalHttpUrl(rawUrl: string): string | null {
  const clean = String(rawUrl || "").trim();
  if (clean.startsWith("https://") || clean.startsWith("http://")) {
    return clean;
  }
  return null;
}

function consensusPct(part: number, total: number): number {
  if (!Number.isFinite(part) || !Number.isFinite(total) || total <= 0) return 0;
  return Math.max(0, Math.min(100, (part / total) * 100));
}

export function StockKolReviewsCard({
  symbol,
  stockName,
}: {
  symbol: string;
  stockName?: string;
}) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [payload, setPayload] = useState<StockKolReviewsPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);

  const loadReviews = useCallback(() => {
    if (!symbol) return;
    let cancelled = false;
    setLoading(true);
    kolApi
      .getStockReviews(symbol, accessToken)
      .then((res) => {
        if (!cancelled) setPayload(res);
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, accessToken]);

  useEffect(() => {
    const cleanup = loadReviews();
    return cleanup;
  }, [loadReviews]);

  const handleOnDemandAnalyze = async () => {
    if (!symbol || analyzing) return;
    if (!accessToken) {
      pushToast({
        title: "请先登录后再触发实时拉取或流派速评",
        tone: "warn",
      });
      return;
    }
    setAnalyzing(true);
    try {
      const res = await kolApi.refreshStockReviews(symbol, accessToken, false);
      setPayload(res);
      if (res.consensus.real_count > 0) {
        pushToast({
          title: res.cache_hit ? "已命中近2小时社区缓存点评" : "已同步最新公开社区选手点评",
          tone: "success",
        });
      } else {
        pushToast({
          title: "今日暂无真实大V公开提及，已生成流派推演速评",
          tone: "info",
        });
      }
    } catch (err) {
      const msg =
        err instanceof ApiError && err.message
          ? err.message
          : "即时获取失败，请稍后再试";
      pushToast({ title: msg, tone: "warn" });
    } finally {
      setAnalyzing(false);
    }
  };

  const cons = payload?.consensus;
  const reviews = payload?.reviews ?? [];
  const total = cons?.total ?? 0;

  return (
    <div className="space-y-2 p-3">
      {/* Card Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <MessageSquareQuote className="h-3.5 w-3.5 shrink-0 text-gold" />
          <span className="whitespace-nowrap font-semibold text-ink1">选手点评</span>
          {cons && cons.total > 0 && (
            <span className="font-mono-num shrink-0 rounded-subtle bg-subtle px-1.5 py-0.5 text-[11px] text-ink2">
              {cons.real_count > 0 ? `实盘${cons.real_count}` : ""}
              {cons.real_count > 0 && cons.ai_count > 0 ? " / " : ""}
              {cons.ai_count > 0 ? `推演${cons.ai_count}` : ""}
            </span>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Link
            href={
              "/agent?tab=kol&view=leaderboard&sub=leaderboard" +
              (symbol ? `&symbol=${encodeURIComponent(symbol)}` : "")
            }
            className="rounded-subtle border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] font-semibold text-ink2 hover:border-optic hover:text-optic"
          >
            胜率榜 →
          </Link>
          <button
            type="button"
            onClick={handleOnDemandAnalyze}
            disabled={analyzing}
            title={
              accessToken
                ? "全网公开社区检索或生成流派视角速评"
                : "登录后可触发全网拉取或流派视角速评"
            }
            className="flex shrink-0 items-center gap-1 rounded-subtle border border-gold/40 bg-gold/10 px-2 py-0.5 text-[10px] font-semibold text-gold hover:bg-gold/20 disabled:opacity-50"
          >
            {analyzing ? (
              <RefreshCw className="h-3 w-3 animate-spin" />
            ) : (
              <Sparkles className="h-3 w-3" />
            )}
            {analyzing ? "检索中..." : "速评"}
          </button>
        </div>
      </div>

      {/* 4-Stance Consensus Bar */}
      {cons && total > 0 && (
        <div className="space-y-1 rounded-subtle bg-subtle/60 px-2 py-1.5">
          <div className="flex flex-wrap items-center justify-between gap-1 text-[11px]">
            <span className="font-semibold text-ink1">{cons.summary_label}</span>
            <div className="font-mono-num flex items-center gap-2 text-[11px]">
              <span className="text-up">看多 {cons.bull}</span>
              <span className="text-gold">低吸 {cons.pullback}</span>
              <span className="text-ink2">分歧 {cons.diverge}</span>
              <span className="text-down">避险 {cons.bear}</span>
            </div>
          </div>
          <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-subtle">
            {cons.bull > 0 && (
              <div
                className="h-full bg-up"
                style={{ width: `${consensusPct(cons.bull, total)}%` }}
              />
            )}
            {cons.pullback > 0 && (
              <div
                className="h-full bg-gold"
                style={{ width: `${consensusPct(cons.pullback, total)}%` }}
              />
            )}
            {cons.diverge > 0 && (
              <div
                className="h-full bg-ink2/50"
                style={{ width: `${consensusPct(cons.diverge, total)}%` }}
              />
            )}
            {cons.bear > 0 && (
              <div
                className="h-full bg-down"
                style={{ width: `${consensusPct(cons.bear, total)}%` }}
              />
            )}
          </div>
        </div>
      )}

      {/* Body */}
      {loading && reviews.length === 0 ? (
        <div className="py-3 text-center text-[11px] text-ink2">
          正在检索 {stockName || symbol} 近期公开选手点评...
        </div>
      ) : reviews.length === 0 ? (
        <EmptyState title="近 7 日暂无公开点评" action={
          <button
            type="button"
            onClick={handleOnDemandAnalyze}
            disabled={analyzing}
            className="inline-flex items-center gap-1 rounded-subtle bg-optic/15 px-3 py-1 text-[11px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)] disabled:opacity-50"
          >
            <Sparkles className="h-3 w-3" />
            {accessToken ? "检索或推演" : "登录后检索或推演"}
          </button>
        } />
      ) : (
        <div className="space-y-1.5">
          {reviews.map((rev: KolReviewItem) => {
            const tierMeta = tierBadgeMeta(rev.author_tier, rev.is_ai_simulated);
            const stMeta = stanceMeta(rev.stance);
            const extUrl = safeExternalHttpUrl(rev.source_url);
            const sc = rev.scorecard;
            return (
              <div
                key={rev.review_id}
                className={`space-y-1 rounded-subtle border p-2 text-[11px] ${
                  rev.is_ai_simulated
                    ? "border-optic/30 bg-optic/5"
                    : "border-hairline/80 bg-subtle/50"
                }`}
              >
                {/* Row 1: Author + Tier + Reliability + Stance */}
                <div className="flex flex-wrap items-center justify-between gap-1">
                  <div className="flex min-w-0 flex-wrap items-center gap-1">
                    <span className={`rounded-subtle border px-1 py-0.5 text-[11px] font-bold ${tierMeta.cls}`}>
                      {tierMeta.label}
                    </span>
                    {(rev.is_ai_simulated || rev.author_tier === "AI") && (
                      <InfoTip label="推演说明" content="基于公开行情与规则推演，仅供参考" />
                    )}
                    {!rev.is_ai_simulated && rev.author_tier !== "AI" ? (
                      <Link
                        href={`/agent?tab=kol&view=leaderboard&author=${encodeURIComponent(
                          rev.author_id || rev.author_name
                        )}${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ""}`}
                        title="查看该博主 30 日胜率档案"
                        className="truncate font-semibold text-ink1 hover:text-optic hover:underline"
                      >
                        {rev.author_name}
                      </Link>
                    ) : (
                      <span className="truncate font-semibold text-ink1">{rev.author_name}</span>
                    )}
                    {sc && sc.verified_calls > 0 && (
                      <span
                        className={`font-mono-num rounded-subtle border px-1 py-0.5 text-[11px] font-semibold ${reliabilityCls(
                          sc.reliability_tag
                        )}`}
                      >
                        30日胜率 {sc.t1_win_rate.toFixed(0)}% · {sc.reliability_tag}
                      </span>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    <span className={`rounded-subtle border px-1.5 py-0.5 text-[11px] font-bold ${stMeta.cls}`}>
                      {stMeta.label}
                    </span>
                    {rev.crosscheck_grade && (
                      <span
                        className={`rounded-subtle border px-1 py-0.5 text-[11px] font-semibold ${crosscheckCls(
                          rev.crosscheck_grade
                        )}`}
                      >
                        {rev.crosscheck_grade}
                      </span>
                    )}
                  </div>
                </div>

                {/* Summary */}
                <p className="leading-relaxed text-ink1">{rev.summary_text}</p>

                {/* Key levels + Cross-check note */}
                {(rev.key_levels_text || rev.crosscheck_note) && (
                  <div className="space-y-0.5 text-[10px]">
                    {rev.key_levels_text && (
                      <div className="font-mono-num text-gold">关键锚定：{rev.key_levels_text}</div>
                    )}
                    {rev.crosscheck_note && <div className="text-ink2">{rev.crosscheck_note}</div>}
                  </div>
                )}

                {/* Provenance Footer */}
                <div className="flex items-center justify-between gap-2 border-t border-hairline/60 pt-1 text-[11px] text-ink2">
                  <span className="font-mono-num truncate">
                    {rev.source_platform} · {rev.published_at || rev.trade_date}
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
      )}

    </div>
  );
}
