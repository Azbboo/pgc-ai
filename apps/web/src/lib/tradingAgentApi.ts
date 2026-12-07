import {
  API_BASE,
  ApiError,
  notifySessionExpired,
  request,
  silentRefreshAccessToken,
} from "@/lib/httpClient";
import { useAuthStore } from "@/stores/useAuthStore";
import type {
  AdminAgentOpsConfig,
  AgentBriefingsBundle,
  AgentEpisodicMemory,
  AgentLedgerScorecard,
  AgentPickItem,
  AgentProposalItem,
  AgentRawIntelItem,
  AgentSlotKind,
  AgentStyleMode,
  AtlasOverlaysPayload,
  StockAgentVerdictPayload,
  UserTradingProfile,
} from "@/types/tradingAgent";

export interface SseEventPacket {
  event: string;
  data: Record<string, unknown>;
}

function parseSseBlock(blk: string, onEvent: (pkt: SseEventPacket) => void): void {
  const lines = blk.split("\n");
  let evt = "message";
  const dataLines: string[] = [];
  for (const ln of lines) {
    if (ln.startsWith("event:")) evt = ln.slice(6).trim();
    else if (ln.startsWith("data:")) dataLines.push(ln.slice(5).trim());
  }
  const raw = dataLines.join("\n");
  if (!raw) return;
  try {
    onEvent({ event: evt, data: JSON.parse(raw) as Record<string, unknown> });
  } catch {
    onEvent({ event: evt, data: { text: raw } });
  }
}

export async function consumeSsePost(
  path: string,
  body: unknown,
  token: string | null | undefined,
  onEvent: (pkt: SseEventPacket) => void,
  signal?: AbortSignal
): Promise<void> {
  const buildHeaders = (tok: string | null | undefined): Record<string, string> => {
    const h: Record<string, string> = {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      "Cache-Control": "no-cache",
    };
    if (tok) h.Authorization = `Bearer ${tok}`;
    return h;
  };

  const effectiveToken = token ?? useAuthStore.getState().accessToken;
  let res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: buildHeaders(effectiveToken),
    credentials: "include",
    cache: "no-store",
    body: JSON.stringify(body),
    signal,
  });

  // Seamless 401 silent token refresh & single retry (matches REST httpClient behavior)
  if (res.status === 401) {
    const freshToken = await silentRefreshAccessToken();
    if (freshToken) {
      res = await fetch(`${API_BASE}${path}`, {
        method: "POST",
        headers: buildHeaders(freshToken),
        credentials: "include",
        cache: "no-store",
        body: JSON.stringify(body),
        signal,
      });
    }
    if (res.status === 401) {
      notifySessionExpired();
      throw new ApiError("登录状态已过期，请重新登录后开启参谋对话", 401);
    }
  }

  if (!res.ok) {
    let msg = `请求失败 (${res.status})`;
    try {
      const errJson = (await res.json()) as { detail?: string };
      if (errJson?.detail) msg = String(errJson.detail);
    } catch {
      // ignore parse failure
    }
    throw new ApiError(msg, res.status);
  }

  const reader = res.body?.getReader();
  if (!reader) return;
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        buffer += decoder.decode();
        const tail = buffer.replace(/\r\n/g, "\n").trim();
        if (tail) {
          for (const blk of tail.split("\n\n")) {
            parseSseBlock(blk, onEvent);
          }
        }
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      const normalized = buffer.replace(/\r\n/g, "\n");
      const blocks = normalized.split("\n\n");
      buffer = blocks.pop() ?? "";
      for (const blk of blocks) {
        parseSseBlock(blk, onEvent);
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export const tradingAgentApi = {
  getFeed: (params?: { category?: string; track_key?: string; q?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.track_key) qs.set("track_key", params.track_key);
    if (params?.q) qs.set("q", params.q);
    if (params?.limit) qs.set("limit", String(params.limit));
    const qstr = qs.toString();
    return request<AgentRawIntelItem[]>(`/trading-agent/feed${qstr ? `?${qstr}` : ""}`);
  },

  getBriefingsLatest: (token?: string | null) =>
    request<AgentBriefingsBundle>("/trading-agent/briefings/latest", { token }),

  streamMission: (
    payload: {
      query: string;
      style_mode: AgentStyleMode;
      include_web_search?: boolean;
      include_personal_clips?: boolean;
      max_picks?: number;
    },
    token: string | null | undefined,
    onEvent: (pkt: SseEventPacket) => void,
    signal?: AbortSignal
  ) => consumeSsePost("/trading-agent/missions/stream", payload, token, onEvent, signal),

  streamAdvisorChat: (
    payload: {
      message: string;
      session_id?: string | null;
      symbol?: string | null;
      deep_consult?: boolean;
    },
    token: string | null | undefined,
    onEvent: (pkt: SseEventPacket) => void,
    signal?: AbortSignal
  ) => consumeSsePost("/trading-agent/chat/stream", payload, token, onEvent, signal),

  getStockVerdict: (symbol: string, token?: string | null) =>
    request<StockAgentVerdictPayload>(`/trading-agent/stock/${encodeURIComponent(symbol)}/verdict`, { token }),

  getAtlasOverlays: (tradeDate?: string) =>
    request<AtlasOverlaysPayload>(
      `/trading-agent/atlas-overlays${tradeDate ? `?trade_date=${encodeURIComponent(tradeDate)}` : ""}`
    ),

  getReviewPicks: (tradeDate?: string, token?: string | null) =>
    request<{ trade_date: string; items: AgentPickItem[] }>(
      `/trading-agent/review-picks${tradeDate ? `?trade_date=${encodeURIComponent(tradeDate)}` : ""}`,
      { token }
    ),

  pickAction: (
    pickId: string,
    body: {
      action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST" | "CONFIRM_PENDING" | "DISMISS";
      group_name?: string;
      planned_pct?: number;
    },
    token?: string | null
  ) =>
    request<Record<string, unknown>>(`/trading-agent/picks/${encodeURIComponent(pickId)}/action`, {
      method: "POST",
      body: JSON.stringify(body),
      token,
    }),

  listProposals: (status?: string, token?: string | null) =>
    request<AgentProposalItem[]>(
      `/trading-agent/proposals${status ? `?status=${encodeURIComponent(status)}` : ""}`,
      { token }
    ),

  resolveProposal: (
    proposalId: string,
    body: { decision: "ACCEPT" | "MODIFY_ACCEPT" | "REJECT"; payload_override?: Record<string, unknown>; note?: string },
    token?: string | null
  ) =>
    request<AgentProposalItem>(`/trading-agent/proposals/${encodeURIComponent(proposalId)}/resolve`, {
      method: "POST",
      body: JSON.stringify(body),
      token,
    }),

  getLedger: (token?: string | null, limit = 30) =>
    request<AgentLedgerScorecard>(`/trading-agent/ledger?limit=${limit}`, { token }),

  getMemories: (token?: string | null) =>
    request<AgentEpisodicMemory[]>("/trading-agent/memories", { token }),

  updateMemory: (
    memoryId: string,
    body: { is_active?: boolean; weight?: number },
    token?: string | null
  ) =>
    request<{ memory_id: string; is_active: boolean; weight: number }>(
      `/trading-agent/memories/${encodeURIComponent(memoryId)}`,
      { method: "PATCH", body: JSON.stringify(body), token }
    ),

  getProfile: (token?: string | null) =>
    request<UserTradingProfile>("/trading-agent/profile", { token }),

  updateProfile: (body: Partial<UserTradingProfile>, token?: string | null) =>
    request<UserTradingProfile>("/trading-agent/profile", {
      method: "PUT",
      body: JSON.stringify(body),
      token,
    }),

  adminGetAgentConfig: () => request<AdminAgentOpsConfig>("/admin/ops/agent-config"),

  adminUpdateAgentConfig: (body: Record<string, unknown>) =>
    request<AdminAgentOpsConfig>("/admin/ops/agent-config", {
      method: "PUT",
      body: JSON.stringify(body),
    }),

  adminTriggerSlot: (body: {
    slot_kind: AgentSlotKind;
    trade_date?: string;
    style_mode?: AgentStyleMode;
    offline_only?: boolean;
  }) =>
    request<Record<string, unknown>>("/admin/ops/agent-trigger", {
      method: "POST",
      body: JSON.stringify(body),
    }),
};
