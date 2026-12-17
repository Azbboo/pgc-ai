import type {
  ApiBarrageActionResponse, ApiBarrageFeedResponse, ApiBarrageMessageItem,
  ApiBarrageMuteItem, ApiBarrageMuteRequest, ApiBarragePostRequest,
  ApiBarrageReactResponse, ApiBarrageSettingsRequest, ApiBarrageSettingsResponse,
} from "@pgc-ai/api-contract";
import { request } from "./httpClient";

export type BarrageChannel = ApiBarrageFeedResponse["channel"];
export type BarrageSource = "ALL" | "SIGNAL" | "TRADER";

const messagePath = (id: string) => "/barrage/messages/" + encodeURIComponent(id);
const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });
const setSettings = (patch: ApiBarrageSettingsRequest) =>
  request<ApiBarrageSettingsResponse>("/barrage/settings", { method: "PUT", body: JSON.stringify(patch) });

export const barrageApi = {
  getRecent({ channel, symbol, source, signal }: {
    channel: BarrageChannel; symbol?: string; source?: BarrageSource; signal?: AbortSignal;
  }) {
    const params = new URLSearchParams({ channel, limit: "50" });
    if (symbol) params.set("symbol", symbol);
    if (source) params.set("source", source);
    return request<ApiBarrageFeedResponse>("/barrage/recent?" + params, { signal });
  },
  postMessage: (body: ApiBarragePostRequest) =>
    request<ApiBarrageMessageItem>("/barrage/messages", post(body)),
  react: (id: string) => request<ApiBarrageReactResponse>(messagePath(id) + "/react", { method: "POST" }),
  deleteMessage: (id: string) => request<ApiBarrageActionResponse>(messagePath(id), { method: "DELETE" }),
  getMutes: () => request<ApiBarrageMuteItem[]>("/barrage/mutes"),
  mute: (body: ApiBarrageMuteRequest) => request<ApiBarrageMuteItem>("/barrage/mutes", post(body)),
  unmute: (id: string) =>
    request<ApiBarrageActionResponse>("/barrage/mutes/" + encodeURIComponent(id), { method: "DELETE" }),
  getSettings: () => request<ApiBarrageSettingsResponse>("/barrage/settings"),
  setSettings,
  setEnabled: (enabled: boolean) => setSettings({ enabled }),
  testStrategySignal: () => request<ApiBarrageMessageItem>("/barrage/admin/test-signal", { method: "POST" }),
};
