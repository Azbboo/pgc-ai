import { request } from "@/lib/httpClient";
import type {
  AuctionDatesPayload,
  AuctionMatrixPayload,
  AuctionOutcomesSummary,
  AuctionSectorHistoryPayload,
  AuctionStockHistoryPayload,
  AuctionStrategyFilter,
} from "@/types/callAuction";

export const callAuctionApi = {
  getAuctionMatrix(
    params: {
      trade_date?: string;
      strategy?: AuctionStrategyFilter;
      sector?: string | null;
      include_preview?: boolean;
    } = {},
  ): Promise<AuctionMatrixPayload> {
    const sp = new URLSearchParams();
    if (params.trade_date) sp.set("trade_date", params.trade_date);
    if (params.strategy) sp.set("strategy", params.strategy);
    if (params.sector) sp.set("sector", params.sector);
    if (params.include_preview !== undefined) sp.set("include_preview", String(params.include_preview));
    const qs = sp.toString() ? `?${sp.toString()}` : "";
    return request<AuctionMatrixPayload>(`/auction/matrix${qs}`);
  },

  getAuctionDates(limit = 60): Promise<AuctionDatesPayload> {
    return request<AuctionDatesPayload>(`/auction/dates?limit=${limit}`);
  },

  getStockAuctionHistory(
    symbol: string,
    params: { trade_date?: string; days?: number } = {},
  ): Promise<AuctionStockHistoryPayload> {
    const sp = new URLSearchParams();
    if (params.trade_date) sp.set("trade_date", params.trade_date);
    if (params.days) sp.set("days", String(params.days));
    const qs = sp.toString() ? `?${sp.toString()}` : "";
    return request<AuctionStockHistoryPayload>(`/auction/stock-history/${encodeURIComponent(symbol)}${qs}`);
  },

  getSectorAuctionHistory(
    themeCode: string,
    params: { trade_date?: string; days?: number } = {},
  ): Promise<AuctionSectorHistoryPayload> {
    const sp = new URLSearchParams();
    if (params.trade_date) sp.set("trade_date", params.trade_date);
    if (params.days) sp.set("days", String(params.days));
    const qs = sp.toString() ? `?${sp.toString()}` : "";
    return request<AuctionSectorHistoryPayload>(`/auction/sector-history/${encodeURIComponent(themeCode)}${qs}`);
  },

  triggerManualAuctionRun(payload: {
    trade_date?: string;
    is_frozen?: boolean;
    run_dual_ai?: boolean;
    samples?: number;
  }): Promise<Record<string, unknown>> {
    return request<Record<string, unknown>>("/auction/run", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getAuctionOutcomes(days = 30): Promise<AuctionOutcomesSummary> {
    return request<AuctionOutcomesSummary>(`/auction/outcomes?days=${days}`);
  },

  getAuctionTraceDetail(symbol: string, tradeDate?: string): Promise<Record<string, unknown>> {
    const qs = tradeDate ? `?trade_date=${encodeURIComponent(tradeDate)}` : "";
    return request<Record<string, unknown>>(`/auction/traces/${encodeURIComponent(symbol)}${qs}`);
  },
};
