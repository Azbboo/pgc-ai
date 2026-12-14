import type {
  ApiOptionStrategyDraft,ApiStressRequest,ApiStressResponse,
  ApiUsCopilotAnalyzeResponse,
  ApiUsExpirationsResponse,
  ApiUsFlowListResponse,
  ApiUsGexStructureResponse,
  ApiUsLabSimulateRequest,
  ApiUsLabSimulateResponse,
  ApiUsMonitorRuleCreateRequest,
  ApiUsMonitorRuleItem,
  ApiUsMonitorRulePatchRequest,
  ApiUsOptionChainResponse,
  ApiUsPositionCloseRequest,
  ApiUsPositionCreateRequest,
  ApiUsPositionItem,
  ApiUsPositionsCreateResponse,
  ApiUsPositionsListResponse,
  ApiUsQuoteBundleResponse,
  ApiUsStrategyCreateRequest,
  ApiUsStrategyItem,
  ApiUsUniverseCreateRequest,
  ApiUsUniverseDeleteResponse,
  ApiUsUniversePatchRequest,
  ApiUsUniverseSymbolItem,
} from "@pgc-ai/api-contract";
import { WS_BASE, request } from "./httpClient";

export function resolveUsWsUrl(wsBase: string = WS_BASE): string {
  const origin = wsBase.split(/[?#]/)[0].replace(/\/+$/, "").replace(/\/ws\/v1$/, "");
  return origin+"/ws/us/options";
}

export const usApi = {
  universe: (includeDisabled = false) =>
    request<ApiUsUniverseSymbolItem[]>(
      `/us/universe${includeDisabled ? "?include_disabled=true" : ""}`
    ),

  createUniverseSymbol: (token: string, payload: ApiUsUniverseCreateRequest) =>
    request<ApiUsUniverseSymbolItem>("/us/universe", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),

  patchUniverseSymbol: (token: string, symbol: string, payload: ApiUsUniversePatchRequest) =>
    request<ApiUsUniverseSymbolItem>(`/us/universe/${encodeURIComponent(symbol)}`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    }),

  deleteUniverseSymbol: (token: string, symbol: string) =>
    request<ApiUsUniverseDeleteResponse>(`/us/universe/${encodeURIComponent(symbol)}`, {
      method: "DELETE",
      token,
    }),

  quote: (
    symbol: string,
    period: "day" | "intraday" | "week" = "day",
    limit = 120
  ) =>
    request<ApiUsQuoteBundleResponse>(
      `/us/quotes/${encodeURIComponent(symbol)}?period=${encodeURIComponent(period)}&limit=${limit}`
    ),

  expirations: (underlying: string) =>
    request<ApiUsExpirationsResponse>(
      `/us/options/${encodeURIComponent(underlying)}/expirations`
    ),

  chain: (underlying: string, expiration?: string | null) => {
    const qs = expiration ? `?expiration=${encodeURIComponent(expiration)}` : "";
    return request<ApiUsOptionChainResponse>(
      `/us/options/${encodeURIComponent(underlying)}/chain${qs}`
    );
  },

  structure: (underlying: string, expiration?: string | null) => {
    const qs = expiration ? `?expiration=${encodeURIComponent(expiration)}` : "";
    return request<ApiUsGexStructureResponse>(
      `/us/options/${encodeURIComponent(underlying)}/structure${qs}`
    );
  },

  flow: (params?: {
    underlying?: string;
    min_premium?: number;
    sentiment?: string;
    min_dte?: number;
    max_dte?: number;
    vol_gt_oi_only?: boolean;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.underlying) qs.set("underlying", params.underlying);
    if (params?.min_premium !== undefined) qs.set("min_premium", String(params.min_premium));
    if (params?.sentiment) qs.set("sentiment", params.sentiment);
    if (params?.min_dte !== undefined) qs.set("min_dte", String(params.min_dte));
    if (params?.max_dte !== undefined) qs.set("max_dte", String(params.max_dte));
    if (params?.vol_gt_oi_only) qs.set("vol_gt_oi_only", "true");
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    const qstr = qs.toString();
    return request<ApiUsFlowListResponse>(`/us/flow${qstr ? `?${qstr}` : ""}`);
  },

  compareLab: (payload:ApiStressRequest) =>
    request<ApiStressResponse>("/us/lab/compare",{method:"POST",body:JSON.stringify(payload)}),

  simulateLab: (payload: ApiUsLabSimulateRequest) =>
    request<ApiUsLabSimulateResponse>("/us/lab/simulate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listStrategies: (token?: string | null) =>
    request<ApiUsStrategyItem[]>("/us/strategies", { token }),

  createStrategy: (token: string, payload: ApiUsStrategyCreateRequest) =>
    request<ApiUsStrategyItem>("/us/strategies", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),

  deleteStrategy: (token: string, strategyId: string) =>
    request<{ deleted: boolean; strategy_id: string }>(
      `/us/strategies/${encodeURIComponent(strategyId)}`,
      { method: "DELETE", token }
    ),

  listPositions: (token?: string | null) =>
    request<ApiUsPositionsListResponse>("/us/positions", { token }),

  createPosition: (token: string, payload: ApiUsPositionCreateRequest) =>
    request<ApiUsPositionsCreateResponse>("/us/positions", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),

  patchPosition: (token: string, positionId: string, reviewNote: string) =>
    request<ApiUsPositionItem>(`/us/positions/${encodeURIComponent(positionId)}`, {
      method: "PATCH",
      token,
      body: JSON.stringify({ review_note: reviewNote }),
    }),

  closePosition: (token: string, positionId: string, payload: ApiUsPositionCloseRequest) =>
    request<ApiUsPositionItem>(`/us/positions/${encodeURIComponent(positionId)}/close`, {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),

  deletePosition: (token: string, positionId: string) =>
    request<{ deleted: boolean; position_id: string }>(
      `/us/positions/${encodeURIComponent(positionId)}`,
      { method: "DELETE", token }
    ),

  listRules: (token?: string | null) =>
    request<ApiUsMonitorRuleItem[]>("/us/monitor/rules", { token }),

  createRule: (token: string, payload: ApiUsMonitorRuleCreateRequest) =>
    request<ApiUsMonitorRuleItem>("/us/monitor/rules", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),

  patchRule: (token: string, ruleId: string, payload: ApiUsMonitorRulePatchRequest) =>
    request<ApiUsMonitorRuleItem>(`/us/monitor/rules/${encodeURIComponent(ruleId)}`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    }),

  deleteRule: (token: string, ruleId: string) =>
    request<{ deleted: boolean; rule_id: string }>(
      `/us/monitor/rules/${encodeURIComponent(ruleId)}`,
      { method: "DELETE", token }
    ),

  copilotAnalyze: (token: string | null, underlying: string, question?: string, signal?: AbortSignal) =>
    request<ApiUsCopilotAnalyzeResponse>("/us/copilot/analyze", {
      method: "POST",
      token,
      signal,
      body: JSON.stringify({ underlying, question }),
    }),

  copilotStrategyDraft: (
    token: string | null,
    underlying: string,
    prompt: string,
    maxLossUsd?: number | null,
    signal?: AbortSignal
  ) =>
    request<ApiOptionStrategyDraft>("/us/copilot/strategy-draft", {
      method: "POST",
      token,
      signal,
      body: JSON.stringify({ underlying, prompt, max_loss_usd: maxLossUsd ?? null }),
    }),
};
