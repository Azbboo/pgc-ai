import type { ApiChatModelCatalogResponse, ApiChatModelOption } from "@pgc-ai/api-contract";
import { request } from "./httpClient";

export type ChatModelOption = ApiChatModelOption;

export function getChatModels(token?: string | null, signal?: AbortSignal) {
  return request<ApiChatModelCatalogResponse>("/agents/models", { token, signal });
}

export const modelChangeKey = "pgc:chat-models:changed";

export function announceModelChange() {
  try {
    window.localStorage.setItem(modelChangeKey, String(Date.now()));
  } catch {
    // The current tab also invalidates its own cache when storage is unavailable.
  }
}
