import { request } from "./httpClient";
import type { StockKolReviewsPayload } from "@/types/terminal";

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
};
