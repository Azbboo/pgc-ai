import type {
  ApiAdminLlmHubResponse, ApiAdminLlmHubUpdate, ApiAdminLlmTestRequest, ApiAdminLlmTestResponse,
} from "@pgc-ai/api-contract";
import { adminRequest } from "./adminApi";

export function getLlmHub() {
  return adminRequest<ApiAdminLlmHubResponse>("/admin/llm/hub");
}

export type VersionedHubUpdate = ApiAdminLlmHubUpdate & { expected_version: number };

export function updateLlmHub(payload: VersionedHubUpdate) {
  return adminRequest<ApiAdminLlmHubResponse>("/admin/llm/hub", {
    method: "PUT", body: JSON.stringify(payload),
  });
}

export function testLlmConnection(payload: ApiAdminLlmTestRequest) {
  return adminRequest<ApiAdminLlmTestResponse>("/admin/llm/test", {
    method: "POST", body: JSON.stringify(payload),
  });
}
