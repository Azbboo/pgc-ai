import type {
  ApiAdminLlmHubResponse, ApiAdminLlmHubUpdate, ApiAdminLlmTestRequest, ApiAdminLlmTestResponse,
} from "@pgc-ai/api-contract";
import { adminRequest } from "./adminApi";

export function getLlmHub() {
  return adminRequest<ApiAdminLlmHubResponse>("/admin/llm/hub");
}

export type VersionedHubUpdate = ApiAdminLlmHubUpdate;

export function updateLlmHub(payload: VersionedHubUpdate) {
  return adminRequest<ApiAdminLlmHubResponse>("/admin/llm/hub", {
    method: "PUT", body: JSON.stringify(payload),
  });
}

type ProbePayload = ApiAdminLlmTestRequest & (
  | { profile_id: string; expected_version: number }
  | { profile_id?: never; api_key: string }
);

export function testLlmConnection(payload: ProbePayload) {
  return adminRequest<ApiAdminLlmTestResponse>("/admin/llm/test", {
    method: "POST", body: JSON.stringify(payload),
  });
}
