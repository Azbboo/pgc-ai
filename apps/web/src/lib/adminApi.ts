import type {
  ApiAdminAiUsageResponse,
  ApiAdminAnnouncementItem,
  ApiAdminAnnouncementsListResponse,
  ApiAdminCodeItem,
  ApiAdminCodesListResponse,
  ApiAdminMembershipGrantResponse,
  ApiAdminPlanItem,
  ApiAdminPlansListResponse,
  ApiAdminQuotaOverridesResponse,
  ApiAdminSessionKickResponse,
  ApiAdminSettingsResponse,
  ApiAdminSettingsUpdateRequest,
  ApiAdminUsUniverseResponse,
  ApiAdminUserCreateRequest,
  ApiAdminUserPatchRequest,
  ApiAdminUserStatusRequest,
  ApiAdminUserSummary,
  ApiAdminUsersListResponse,
  ApiAiMeteringPolicyResponse,
  ApiAiMeteringPolicyUpdateRequest,
  ApiAnnouncementCreateRequest,
  ApiAnnouncementDeleteResponse,
  ApiAnnouncementUpdateRequest,
  ApiBatchCodeCreateRequest,
  ApiForceLogoutRequest,
  ApiForceLogoutResponse,
  ApiIntelRefreshRequest,
  ApiMembershipGrantRequest,
  ApiPlanUpdateRequest,
  ApiProposalActionRequest,
  ApiQuotaOverridesRequest,
  ApiResetPasswordRequest,
  ApiResetPasswordResponse,
  ApiStrategyEvolutionRunRequest,
  ApiUsUniverseCreateRequest,
  ApiUsUniverseDeleteResponse,
  ApiUsUniversePatchRequest,
  ApiUsUniverseSymbolItem,
} from "@pgc-ai/api-contract";
import type {
  AdminAuditLogsListTyped,
  AdminBatchCodeCreateTyped,
  AdminEvolutionMutationResponse,
  AdminLedgerListTyped,
  AdminOpsOverviewTyped,
  AdminOverviewTyped,
  AdminTriggerSyncResponse,
  AdminUserDetailTyped,
} from "@/components/admin/adminTypes";
import { API_BASE, ApiError } from "@/lib/httpClient";
import { performLocalLogout, useAuthStore } from "@/stores/useTerminalStore";
import type { AuthUser } from "@/types/core";
import type { StrategyEvolutionPayload } from "@/types/screener";

let refreshInFlight: Promise<string | null> | null = null;

function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null) continue;
    const s = String(v).trim();
    if (!s) continue;
    qs.set(k, s);
  }
  const str = qs.toString();
  return str ? `?${str}` : "";
}

async function parseErrorDetail(res: Response, fallback: string): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown; message?: unknown };
    if (typeof body?.detail === "string" && body.detail.trim()) return body.detail;
    if (typeof body?.message === "string" && body.message.trim()) return body.message;
  } catch {
    // ignore non-JSON error responses
  }
  return fallback;
}

/**
 * Single-flight silent session refresh for `/admin` routes.
 * Updates `useAuthStore` on success; clears local session on failure.
 */
export async function refreshAdminSession(): Promise<string | null> {
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = (async () => {
    try {
      const res = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        cache: "no-store",
      });
      if (!res.ok) {
        performLocalLogout();
        return null;
      }
      const data = (await res.json()) as { access_token?: string; user?: AuthUser };
      if (!data?.access_token || !data?.user) {
        performLocalLogout();
        return null;
      }
      useAuthStore.getState().setAuth(data.user, data.access_token);
      return data.access_token;
    } catch {
      performLocalLogout();
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

function resolveToken(explicitToken?: string | null): string | null {
  return explicitToken ?? useAuthStore.getState().accessToken;
}

export async function adminRequest<T>(
  path: string,
  options: RequestInit & { token?: string | null } = {},
  retried = false
): Promise<T> {
  const { token: explicitToken, headers, ...rest } = options;
  const token = resolveToken(explicitToken);
  const finalHeaders: Record<string, string> = {
    "Content-Type": "application/json",
    ...(headers as Record<string, string> | undefined),
  };
  if (token) {
    finalHeaders["Authorization"] = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers: finalHeaders,
    credentials: "include",
    cache: "no-store",
  });

  if (res.status === 401) {
    if (!retried) {
      const nextToken = await refreshAdminSession();
      if (nextToken) {
        return adminRequest<T>(path, { ...options, token: nextToken }, true);
      }
    }
    performLocalLogout();
    throw new ApiError("登录状态已失效，请重新登录", 401);
  }

  if (res.status === 403) {
    throw new ApiError("权限不足：仅管理员可执行此操作", 403);
  }

  if (!res.ok) {
    const detail = await parseErrorDetail(res, `操作失败 (${res.status})`);
    throw new ApiError(detail, res.status);
  }

  return (await res.json()) as T;
}

export function extractCsvFilename(contentDisposition: string | null): string {
  if (contentDisposition) {
    const utfMatch = contentDisposition.match(/filename\*=UTF-8''([^;\n]+)/i);
    if (utfMatch?.[1]) {
      try {
        return decodeURIComponent(utfMatch[1].trim().replace(/^["']|["']$/g, ""));
      } catch {
        // fallback below
      }
    }
    const plainMatch = contentDisposition.match(/filename="?([^";\n]+)"?/i);
    if (plainMatch?.[1]) {
      return plainMatch[1].trim();
    }
  }
  const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14);
  return `audit_logs_${stamp}.csv`;
}

export interface AdminLogFilterParams {
  category?: string;
  action?: string;
  actor?: string;
  actor_user_id?: string;
  target_user_id?: string;
  outcome?: string;
  q?: string;
  start_at?: string;
  end_at?: string;
  limit?: number;
  offset?: number;
}

export async function exportLogsCsv(
  params: AdminLogFilterParams = {},
  tokenOverride?: string | null,
  retried = false
): Promise<{ blob: Blob; filename: string }> {
  const query = buildQuery({
    category: params.category,
    action: params.action,
    actor: params.actor,
    actor_user_id: params.actor_user_id,
    target_user_id: params.target_user_id,
    outcome: params.outcome,
    q: params.q,
    start_at: params.start_at,
    end_at: params.end_at,
    limit: params.limit ?? 5000,
  });
  const token = resolveToken(tokenOverride);
  const headers: Record<string, string> = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const res = await fetch(`${API_BASE}/admin/logs/export${query}`, {
    method: "GET",
    headers,
    credentials: "include",
    cache: "no-store",
  });

  if (res.status === 401) {
    if (!retried) {
      const nextToken = await refreshAdminSession();
      if (nextToken) {
        return exportLogsCsv(params, nextToken, true);
      }
    }
    performLocalLogout();
    throw new ApiError("登录状态已失效，请重新登录", 401);
  }

  if (res.status === 403) {
    throw new ApiError("权限不足：仅管理员可执行此操作", 403);
  }

  if (!res.ok) {
    const detail = await parseErrorDetail(res, `导出失败 (${res.status})`);
    throw new ApiError(detail, res.status);
  }

  const blob = await res.blob();
  const filename = extractCsvFilename(res.headers.get("content-disposition"));
  return { blob, filename };
}

export const adminApi = {
  // Module 1: Overview
  getOverview: (days = 14) =>
    adminRequest<AdminOverviewTyped>(`/admin/overview${buildQuery({ days })}`),

  // Module 2: Users & Sessions
  listUsers: (params: {
    q?: string;
    status?: string;
    plan_code?: string;
    activity?: string;
    role?: string;
    limit?: number;
    offset?: number;
  }) => adminRequest<ApiAdminUsersListResponse>(`/admin/users${buildQuery(params)}`),

  createUser: (payload: ApiAdminUserCreateRequest) =>
    adminRequest<ApiAdminUserSummary>("/admin/users", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getUserDetail: (userId: string) =>
    adminRequest<AdminUserDetailTyped>(`/admin/users/${encodeURIComponent(userId)}`),

  patchUser: (userId: string, payload: ApiAdminUserPatchRequest) =>
    adminRequest<ApiAdminUserSummary>(`/admin/users/${encodeURIComponent(userId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  setUserStatus: (userId: string, payload: ApiAdminUserStatusRequest) =>
    adminRequest<ApiAdminUserSummary>(`/admin/users/${encodeURIComponent(userId)}/status`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  forceLogout: (userId: string, payload?: ApiForceLogoutRequest) =>
    adminRequest<ApiForceLogoutResponse>(
      `/admin/users/${encodeURIComponent(userId)}/force-logout`,
      {
        method: "POST",
        body: JSON.stringify(payload ?? {}),
      }
    ),

  kickSession: (userId: string, sessionId: string) =>
    adminRequest<ApiAdminSessionKickResponse>(
      `/admin/users/${encodeURIComponent(userId)}/sessions/${encodeURIComponent(sessionId)}`,
      { method: "DELETE" }
    ),

  resetPassword: (userId: string, payload?: ApiResetPasswordRequest) =>
    adminRequest<ApiResetPasswordResponse>(
      `/admin/users/${encodeURIComponent(userId)}/reset-password`,
      {
        method: "POST",
        body: JSON.stringify(payload ?? {}),
      }
    ),

  // Module 3: Membership, Plans, Overrides, Ledger & Codes
  listPlans: () => adminRequest<ApiAdminPlansListResponse>("/admin/plans"),

  updatePlan: (planCode: string, payload: ApiPlanUpdateRequest) =>
    adminRequest<ApiAdminPlanItem>(`/admin/plans/${encodeURIComponent(planCode)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  grantMembership: (userId: string, payload: ApiMembershipGrantRequest) =>
    adminRequest<ApiAdminMembershipGrantResponse>(
      `/admin/users/${encodeURIComponent(userId)}/membership`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  setQuotaOverrides: (userId: string, payload: ApiQuotaOverridesRequest) =>
    adminRequest<ApiAdminQuotaOverridesResponse>(
      `/admin/users/${encodeURIComponent(userId)}/quota-overrides`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    ),

  listLedger: (params: {
    user_id?: string;
    source?: string;
    action?: string;
    limit?: number;
    offset?: number;
  }) => adminRequest<AdminLedgerListTyped>(`/admin/membership/ledger${buildQuery(params)}`),

  listCodes: (params: {
    code_type?: string;
    status?: string;
    batch_no?: string;
    plan_code?: string;
    q?: string;
    limit?: number;
    offset?: number;
  }) => adminRequest<ApiAdminCodesListResponse>(`/admin/codes${buildQuery(params)}`),

  batchCreateCodes: (payload: ApiBatchCodeCreateRequest) =>
    adminRequest<AdminBatchCodeCreateTyped>("/admin/codes/batch", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  voidCode: (codeId: string) =>
    adminRequest<ApiAdminCodeItem>(`/admin/codes/${encodeURIComponent(codeId)}/void`, {
      method: "POST",
    }),

  // Module 4: Audit Logs & Export
  listLogs: (params: AdminLogFilterParams) =>
    adminRequest<AdminAuditLogsListTyped>(`/admin/logs${buildQuery({ ...params })}`),

  exportLogsCsv,

  // Module 5: AI Usage & Metering Policy
  getAiUsage: (params: { days?: number; agent_role?: string; top_limit?: number }) =>
    adminRequest<ApiAdminAiUsageResponse>(`/admin/ai-usage${buildQuery(params)}`),

  getAiMeteringPolicy: () =>
    adminRequest<ApiAiMeteringPolicyResponse>("/admin/ai-metering/policy"),

  updateAiMeteringPolicy: (payload: ApiAiMeteringPolicyUpdateRequest) =>
    adminRequest<ApiAiMeteringPolicyResponse>("/admin/ai-metering/policy", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  // Module 6: Announcements
  listAnnouncements: (params: {
    status?: string;
    kind?: string;
    q?: string;
    limit?: number;
    offset?: number;
  }) =>
    adminRequest<ApiAdminAnnouncementsListResponse>(`/admin/announcements${buildQuery(params)}`),

  createAnnouncement: (payload: ApiAnnouncementCreateRequest) =>
    adminRequest<ApiAdminAnnouncementItem>("/admin/announcements", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateAnnouncement: (announcementId: string, payload: ApiAnnouncementUpdateRequest) =>
    adminRequest<ApiAdminAnnouncementItem>(
      `/admin/announcements/${encodeURIComponent(announcementId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    ),

  deleteAnnouncement: (announcementId: string) =>
    adminRequest<ApiAnnouncementDeleteResponse>(
      `/admin/announcements/${encodeURIComponent(announcementId)}`,
      { method: "DELETE" }
    ),

  // Module 7: Platform Settings, Ops, Strategy Governance & US Universe
  getSettings: () => adminRequest<ApiAdminSettingsResponse>("/admin/settings"),

  updateSettings: (payload: ApiAdminSettingsUpdateRequest) =>
    adminRequest<ApiAdminSettingsResponse>("/admin/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  getOpsOverview: () => adminRequest<AdminOpsOverviewTyped>("/admin/ops/overview"),

  listUsUniverse: (includeDisabled = true) =>
    adminRequest<ApiAdminUsUniverseResponse>(
      `/admin/ops/us-universe${buildQuery({ include_disabled: includeDisabled })}`
    ),

  upsertUsUniverse: (payload: ApiUsUniverseCreateRequest) =>
    adminRequest<ApiUsUniverseSymbolItem>("/admin/ops/us-universe", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  patchUsUniverse: (symbol: string, payload: ApiUsUniversePatchRequest) =>
    adminRequest<ApiUsUniverseSymbolItem>(`/admin/ops/us-universe/${encodeURIComponent(symbol)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteUsUniverse: (symbol: string) =>
    adminRequest<ApiUsUniverseDeleteResponse>(
      `/admin/ops/us-universe/${encodeURIComponent(symbol)}`,
      { method: "DELETE" }
    ),

  syncDirectory: () =>
    adminRequest<AdminTriggerSyncResponse>("/market/sync-directory", { method: "POST" }),

  triggerMarketSync: () =>
    adminRequest<AdminTriggerSyncResponse>("/system/sync", { method: "POST" }),

  refreshScreener: () =>
    adminRequest<AdminTriggerSyncResponse>("/screener/refresh", { method: "POST" }),

  refreshIntel: (payload: ApiIntelRefreshRequest = { mode: "all" }) =>
    adminRequest<AdminTriggerSyncResponse>("/intel/refresh", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getStrategyEvolution: () => adminRequest<StrategyEvolutionPayload>("/strategy/evolution"),

  runStrategyEvolution: (payload: ApiStrategyEvolutionRunRequest) =>
    adminRequest<AdminEvolutionMutationResponse>("/strategy/evolution/run", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  actOnEvolutionProposal: (proposalId: string, payload: ApiProposalActionRequest) =>
    adminRequest<AdminEvolutionMutationResponse>(
      `/strategy/evolution/proposals/${encodeURIComponent(proposalId)}/action`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  rollbackStrategyVersion: (versionId: string) =>
    adminRequest<AdminEvolutionMutationResponse>(
      `/strategy/versions/${encodeURIComponent(versionId)}/rollback`,
      { method: "POST" }
    ),
};
