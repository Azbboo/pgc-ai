import type { KolReviewItem, KolReviewStance, KolStanceCounts } from "@/types/intel";

export type KolFeedSortMode = "latest" | "most_discussed" | "bull_consensus";
export type KolFeedStanceFilter = "ALL" | KolReviewStance;

export interface GroupedStockReviews {
  symbol: string;
  stockName: string;
  reviews: KolReviewItem[];
  uniqueAuthors: string[];
  stanceCounts: KolStanceCounts;
  hasHotRankBadge: boolean;
  hotRankNote: string;
  latestPublishedAt: string;
  latestTimestampMs: number;
}

export function isSystemHotReview(rev: KolReviewItem): boolean {
  if (rev.is_system_hot) return true;
  const name = (rev.author_name || "").trim();
  return (
    name === "淘股吧人气热榜" ||
    name === "股吧高赞帖" ||
    name.includes("人气热榜") ||
    name.includes("高赞帖")
  );
}

function toTimestampMs(publishedAt: string, tradeDate: string): number {
  const raw = (publishedAt || tradeDate || "").trim();
  if (!raw) return 0;
  const isoCandidate = raw.includes("T") ? raw : raw.replace(" ", "T");
  const parsed = Date.parse(isoCandidate);
  return Number.isFinite(parsed) ? parsed : 0;
}

export function formatShortReviewTime(publishedAt: string, tradeDate: string): string {
  const raw = (publishedAt || "").trim();
  const hmMatch = raw.match(/(\d{2}-\d{2})\s+(\d{2}:\d{2})/);
  if (hmMatch) return `${hmMatch[1]} ${hmMatch[2]}`;
  if (raw.length >= 10) return raw.slice(5, 16);
  const td = (tradeDate || "").trim();
  return td.length >= 10 ? td.slice(5, 10) : td || "--";
}

export function groupReviewsByStock(reviews: KolReviewItem[]): GroupedStockReviews[] {
  const buckets = new Map<
    string,
    {
      symbol: string;
      stockName: string;
      reviews: KolReviewItem[];
      authorSet: Set<string>;
      stanceCounts: KolStanceCounts;
      hasHotRankBadge: boolean;
      hotRankNote: string;
      latestPublishedAt: string;
      latestTimestampMs: number;
    }
  >();

  for (const rev of reviews) {
    const sym = (rev.symbol || "").trim().toUpperCase();
    if (!sym) continue;
    let bucket = buckets.get(sym);
    if (!bucket) {
      bucket = {
        symbol: sym,
        stockName: rev.stock_name || sym,
        reviews: [],
        authorSet: new Set<string>(),
        stanceCounts: { BULL: 0, PULLBACK: 0, DIVERGE: 0, BEAR: 0 },
        hasHotRankBadge: false,
        hotRankNote: "",
        latestPublishedAt: "",
        latestTimestampMs: 0,
      };
      buckets.set(sym, bucket);
    }

    if (!bucket.stockName || bucket.stockName === sym) {
      if (rev.stock_name) bucket.stockName = rev.stock_name;
    }

    if (isSystemHotReview(rev)) {
      bucket.hasHotRankBadge = true;
      if (!bucket.hotRankNote && rev.summary_text) {
        bucket.hotRankNote = rev.summary_text;
      }
      continue;
    }

    bucket.reviews.push(rev);
    if (rev.author_name) bucket.authorSet.add(rev.author_name);
    bucket.stanceCounts[rev.stance] = (bucket.stanceCounts[rev.stance] ?? 0) + 1;

    const ts = toTimestampMs(rev.published_at, rev.trade_date);
    if (ts >= bucket.latestTimestampMs) {
      bucket.latestTimestampMs = ts;
      bucket.latestPublishedAt = rev.published_at || rev.trade_date;
    }
  }

  const result: GroupedStockReviews[] = [];
  for (const b of buckets.values()) {
    if (b.reviews.length === 0) continue;
    b.reviews.sort(
      (a, c) =>
        toTimestampMs(c.published_at, c.trade_date) - toTimestampMs(a.published_at, a.trade_date)
    );
    const orderedAuthors: string[] = [];
    const seenAuth = new Set<string>();
    for (const r of b.reviews) {
      if (r.author_name && !seenAuth.has(r.author_name)) {
        seenAuth.add(r.author_name);
        orderedAuthors.push(r.author_name);
      }
    }
    result.push({
      symbol: b.symbol,
      stockName: b.stockName,
      reviews: b.reviews,
      uniqueAuthors: orderedAuthors,
      stanceCounts: b.stanceCounts,
      hasHotRankBadge: b.hasHotRankBadge,
      hotRankNote: b.hotRankNote,
      latestPublishedAt: b.latestPublishedAt,
      latestTimestampMs: b.latestTimestampMs,
    });
  }

  return result;
}

export function filterAndSortStockGroups(
  groups: GroupedStockReviews[],
  options: {
    stance: KolFeedStanceFilter;
    sortBy: KolFeedSortMode;
    search: string;
  }
): GroupedStockReviews[] {
  const q = options.search.trim().toLowerCase();
  const filtered = groups.filter((g) => {
    if (options.stance !== "ALL" && (g.stanceCounts[options.stance] ?? 0) <= 0) {
      return false;
    }
    if (!q) return true;
    return (
      g.stockName.toLowerCase().includes(q) ||
      g.symbol.toLowerCase().includes(q) ||
      g.uniqueAuthors.some((a) => a.toLowerCase().includes(q)) ||
      g.reviews.some((r) => r.summary_text.toLowerCase().includes(q))
    );
  });

  const sorted = [...filtered];
  sorted.sort((a, b) => {
    if (options.sortBy === "most_discussed") {
      const authDiff = b.uniqueAuthors.length - a.uniqueAuthors.length;
      if (authDiff !== 0) return authDiff;
      const revDiff = b.reviews.length - a.reviews.length;
      if (revDiff !== 0) return revDiff;
      return b.latestTimestampMs - a.latestTimestampMs;
    }
    if (options.sortBy === "bull_consensus") {
      const scoreA = a.stanceCounts.BULL + a.stanceCounts.PULLBACK - a.stanceCounts.BEAR;
      const scoreB = b.stanceCounts.BULL + b.stanceCounts.PULLBACK - b.stanceCounts.BEAR;
      if (scoreB !== scoreA) return scoreB - scoreA;
      const revDiff = b.reviews.length - a.reviews.length;
      if (revDiff !== 0) return revDiff;
      return b.latestTimestampMs - a.latestTimestampMs;
    }
    const tsDiff = b.latestTimestampMs - a.latestTimestampMs;
    if (tsDiff !== 0) return tsDiff;
    return b.reviews.length - a.reviews.length;
  });

  return sorted;
}
