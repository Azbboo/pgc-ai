import type {
  ApiBarrageActionResponse, ApiBarrageFeedResponse, ApiBarrageMessageItem,
  ApiBarrageMuteItem, ApiBarrageMuteRequest, ApiBarragePostRequest,
  ApiBarrageReactResponse, ApiBarrageSettingsResponse,
} from "@pgc-ai/api-contract";
import { request } from "./httpClient";

export type BarrageChannel = ApiBarrageFeedResponse["channel"];

const messagePath = (id: string) => "/barrage/messages/" + encodeURIComponent(id);
const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });

export const barrageApi = {
  getRecent({ channel, symbol, signal }: { channel: BarrageChannel; symbol?: string; signal?: AbortSignal }) {
    const params = new URLSearchParams({ channel, limit: "50" });
    if (symbol) params.set("symbol", symbol);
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
  setEnabled: (enabled: boolean) =>
    request<ApiBarrageSettingsResponse>("/barrage/settings", { method: "PUT", body: JSON.stringify({ enabled }) }),
};
