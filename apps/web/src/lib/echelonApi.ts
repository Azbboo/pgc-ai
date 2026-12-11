import { request } from "./httpClient";
import type {
  EchelonResponse,
  SafetySpaceFilterKey,
  SafetySpaceMatrixResponse,
  SafetySpaceMode,
  SafetySpacePoolKey,
  SafetySpaceSimulateResponse,
  SafetySpaceSortKey,
} from "@/types/terminal";

/** Board ladder, 5-day evolution & 10-day regulatory anomaly safety space endpoints. */
export const echelonApi = {
  echelonBoardLadder: (tradeDate: string, sectorSort: "turnover" | "resonance" = "turnover") =>
    request<EchelonResponse>(
      `/echelon/board-ladder?trade_date=${encodeURIComponent(tradeDate)}&sector_sort=${encodeURIComponent(sectorSort)}`
    ),
  echelonSafetySpace: (
    params: {
      trade_date?: string;
      pool?: SafetySpacePoolKey;
      mode?: SafetySpaceMode;
      assumed_index_pct?: number;
      sort_by?: SafetySpaceSortKey;
      filter_mode?: SafetySpaceFilterKey;
      extra_symbols?: string;
      limit?: number;
    },
    token?: string | null
  ) => {
    const qs = new URLSearchParams();
    if (params.trade_date) qs.set("trade_date", params.trade_date);
    if (params.pool) qs.set("pool", params.pool);
    if (params.mode) qs.set("mode", params.mode);
    if (params.assumed_index_pct !== undefined) {
      qs.set("assumed_index_pct", String(params.assumed_index_pct));
    }
    if (params.sort_by) qs.set("sort_by", params.sort_by);
    if (params.filter_mode) qs.set("filter_mode", params.filter_mode);
    if (params.extra_symbols) qs.set("extra_symbols", params.extra_symbols);
    if (params.limit !== undefined) qs.set("limit", String(params.limit));
    return request<SafetySpaceMatrixResponse>(`/echelon/safety-space?${qs.toString()}`, { token });
  },
  echelonSafetySimulate: (payload: {
    symbol: string;
    trade_date?: string;
    mode?: SafetySpaceMode;
    assumed_index_pct?: number;
    custom_overrides: Record<number, number>;
  }) =>
    request<SafetySpaceSimulateResponse>("/echelon/safety-space/simulate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
