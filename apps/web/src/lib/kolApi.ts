import { request } from "./httpClient";
import type {
  KolAuthorDetailPayload,
  KolAuthorItem,
  KolBatchBadgeItem,
  KolHotRankingsPayload,
  KolReviewItem,
  StockKolReviewsPayload,
} from "@/types/terminal";

export const kolApi = {
  getStockReviews: (symbol: string, token?: string | null, days = 7) =>
    request<StockKolReviewsPayload>(
      `/kol/stocks/${encodeURIComponent(symbol)}/reviews?days=${days}`,
      { token }
    ),

  refreshStockReviews: (symbol: string, token: string, force = false) =>
    request<StockKolReviewsPayload>(
      `/kol/stocks/${encodeURIComponent(symbol)}/refresh${force ? "?force=true" : ""}`,
      { method: "POST", token }
    ),

  listAuthors: (activeOnly = true, token?: string | null, hasReviewsOnly = false) =>
    request<{ authors: KolAuthorItem[]; total: number }>(
      `/kol/authors?active_only=${activeOnly ? "true" : "false"}&has_reviews_only=${
        hasReviewsOnly ? "true" : "false"
      }`,
      { token }
    ),

  getAuthorDetail: (authorId: string, token?: string | null, limit = 30) =>
    request<KolAuthorDetailPayload>(
      `/kol/authors/${encodeURIComponent(authorId)}?limit=${limit}`,
      { token }
    ),

  batchStockBadges: (symbols: string[], days = 7, token?: string | null) =>
    request<{ badges: Record<string, KolBatchBadgeItem> }>("/kol/stocks/batch-badges", {
      method: "POST",
      token,
      body: JSON.stringify({ symbols: symbols.slice(0, 100), days }),
    }),

  listRecentReviews: (limit = 80, includeAi = false, token?: string | null) =>
    request<{ reviews: KolReviewItem[]; total: number }>(
      `/kol/reviews/recent?limit=${limit}&include_ai=${includeAi ? "true" : "false"}`,
      { token }
    ),

  getHotRankings: (days = 3, hideHighRisk = false, token?: string | null) =>
    request<KolHotRankingsPayload>(
      `/kol/rankings?days=${days}&hide_high_risk=${hideHighRisk ? "true" : "false"}`,
      { token }
    ),

  createAuthor: (
    token: string,
    payload: {
      display_name: string;
      tier: "S" | "A" | "B";
      school_tag?: string;
      platform_handles?: Record<string, string>;
      bio?: string;
      is_active?: boolean;
    }
  ) =>
    request<KolAuthorItem>("/kol/authors", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),

  updateAuthor: (
    token: string,
    authorId: string,
    payload: Partial<{
      display_name: string;
      tier: "S" | "A" | "B";
      school_tag: string;
      platform_handles: Record<string, string>;
      bio: string;
      is_active: boolean;
    }>
  ) =>
    request<KolAuthorItem>(`/kol/authors/${encodeURIComponent(authorId)}`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    }),

  deleteAuthor: (token: string, authorId: string) =>
    request<{ deleted: boolean; author_id: string }>(
      `/kol/authors/${encodeURIComponent(authorId)}`,
      { method: "DELETE", token }
    ),

  publishPublicClip: (
    token: string,
    payload: {
      source_platform: string;
      author_name: string;
      title?: string;
      raw_text: string;
      source_url?: string;
      trade_date?: string;
    }
  ) =>
    request<{
      published: boolean;
      trade_date: string;
      mentions_found: number;
      saved_reviews: number;
      deduped: number;
    }>("/kol/clips/public", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),

  triggerSync: (token: string, maxSymbols = 25) =>
    request<Record<string, unknown>>(`/kol/sync?max_symbols=${maxSymbols}`, {
      method: "POST",
      token,
    }),

  triggerBackfill: (token: string, windowDays = 30) =>
    request<Record<string, unknown>>(`/kol/backfill-scorecards?window_days=${windowDays}`, {
      method: "POST",
      token,
    }),
};
