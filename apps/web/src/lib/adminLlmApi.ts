import type {
  ApiAdminLlmHubResponse, ApiAdminLlmHubUpdate, ApiAdminLlmTestRequest, ApiAdminLlmTestResponse,
} from "@pgc-ai/api-contract";
import { adminRequest } from "./adminApi";

export function getLlmHub() {
  return adminRequest<ApiAdminLlmHubResponse>("/admin/llm/hub");
}

export function updateLlmHub(payload: ApiAdminLlmHubUpdate) {
  return adminRequest<ApiAdminLlmHubResponse>("/admin/llm/hub", {
    method: "PUT", body: JSON.stringify(payload),
  });
}

export function testLlmConnection(payload: ApiAdminLlmTestRequest) {
  return adminRequest<ApiAdminLlmTestResponse>("/admin/llm/test", {
    method: "POST", body: JSON.stringify(payload),
  });
}
