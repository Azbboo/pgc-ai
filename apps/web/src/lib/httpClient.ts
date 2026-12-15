import { setSessionHint, useAuthStore } from "@/stores/useAuthStore";
import type { AuthUser } from "@/types/core";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") || "http://localhost:8000/api/v1";

export const WS_BASE = process.env.NEXT_PUBLIC_WS_BASE_URL?.replace(/\/$/, "") || "ws://localhost:8000/ws/v1";

// Streaming requests keep using API_BASE directly to avoid buffering.
export function resolveRestBase(): string {
  if (typeof window === "undefined" || process.env.NEXT_PUBLIC_DISABLE_API_PROXY === "1") return API_BASE;
  const protocol = window.location?.protocol;
  return protocol === "http:" || protocol === "https:" ? "/api/v1" : API_BASE;
}

export class ApiError extends Error {
  status: number;
  retryAfter?: number;

  constructor(message: string, status: number, retryAfter?: number) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

export interface RequestOptions extends RequestInit {
  token?: string | null;
  skipAuthRefresh?: boolean;
}

const AUTH_NO_REFRESH_PATHS = new Set([
  "/auth/login",
  "/auth/register",
  "/auth/refresh",
  "/auth/logout",
  "/auth/public-config",
]);

export function requestOwner() {
  const { authUser, generation } = useAuthStore.getState();
  return { user: authUser?.user_id, generation };
}
type Owner = ReturnType<typeof requestOwner>;
export function requireRequestOwner(owner: Owner) {
  if (owner.generation !== useAuthStore.getState().generation) {
    throw new ApiError("账户已切换，本次操作已停止，请核对当前账户。", 409);
  }
}

let refreshInFlight: { generation: number; task: Promise<string | null> } | null = null;
let sessionExpiredHandler: (() => void) | null = null;

/** Register a callback invoked when silent token refresh fails (e.g., performLocalLogout). */
export function registerSessionHandlers(onExpired: (() => void) | null): void {
  sessionExpiredHandler = onExpired;
}

function handleSessionExpired(): void {
  if (sessionExpiredHandler) {
    sessionExpiredHandler();
    return;
  }
  useAuthStore.getState().clearAuth();
  setSessionHint(false);
}

function parseRetryAfterSeconds(res: Response, detail: string): number | undefined {
  const headerVal = res.headers?.get("Retry-After");
  if (headerVal) {
    const numeric = Number(headerVal.trim());
    if (Number.isFinite(numeric) && numeric > 0) {
      return Math.ceil(numeric);
    }
    const dateMs = Date.parse(headerVal);
    if (Number.isFinite(dateMs)) {
      const diffSec = Math.ceil((dateMs - Date.now()) / 1000);
      if (diffSec > 0) return diffSec;
    }
  }
  if (res.status === 429 && detail) {
    const m = detail.match(/(\d+)\s*秒/);
    if (m) {
      const parsed = Number(m[1]);
      if (Number.isFinite(parsed) && parsed > 0) return parsed;
    }
  }
  return undefined;
}

export function formatApiErrorDetail(rawDetail: unknown, status: number): string {
  const fallback = `操作失败 (${status})`;
  if (typeof rawDetail === "string") {
    const clean = rawDetail.trim();
    return clean || fallback;
  }
  if (Array.isArray(rawDetail)) {
    const parts = rawDetail
      .map((item) => {
        if (typeof item === "string") return item.trim();
        if (item && typeof item === "object") {
          const rec = item as { loc?: unknown; msg?: unknown };
          const rawMsg = typeof rec.msg === "string" ? rec.msg.replace(/^Value error,\s*/i, "").trim() : "";
          const locArr = Array.isArray(rec.loc)
            ? rec.loc.filter((seg) => seg !== "body" && seg !== "query" && seg !== "path")
            : [];
          const field = locArr.length > 0 ? String(locArr[locArr.length - 1]) : "";
          if (rawMsg && field) return `${field}: ${rawMsg}`;
          if (rawMsg) return rawMsg;
        }
        return "";
      })
      .filter(Boolean);
    if (parts.length > 0) {
      return status === 422
        ? `参数校验未通过：${parts.slice(0, 3).join("；")}`
        : parts.slice(0, 3).join("；");
    }
    return fallback;
  }
  if (rawDetail && typeof rawDetail === "object") {
    const rec = rawDetail as { message?: unknown; msg?: unknown; detail?: unknown };
    const nested = rec.message ?? rec.msg ?? rec.detail;
    if (typeof nested === "string" && nested.trim()) return nested.trim();
    try {
      return JSON.stringify(rawDetail);
    } catch {
      return fallback;
    }
  }
  return fallback;
}

async function parseErrorResponse(res: Response): Promise<ApiError> {
  let detail = `操作失败 (${res.status})`;
  try {
    const errBody = await res.json();
    if (errBody?.detail !== undefined && errBody?.detail !== null) {
      detail = formatApiErrorDetail(errBody.detail, res.status);
    }
  } catch {
    // ignore non-JSON error body
  }
  const retryAfter = parseRetryAfterSeconds(res, detail);
  return new ApiError(detail, res.status, retryAfter);
}

export function notifySessionExpired(): void {
  handleSessionExpired();
}

async function refreshFor(owner: Owner): Promise<string | null> {
  try {
    const res = await fetch(`${resolveRestBase()}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      cache: "no-store",
    });
    const data: { access_token?: string; user?: AuthUser } | undefined = res.ok
      ? await res.json()
      : undefined;
    if (owner.generation !== useAuthStore.getState().generation) return null;
    // Browser cookies can have changed in another window. Never transfer the pending
    // action (or its response) to the account returned by that window.
    if (!data?.user?.user_id || !data.access_token || (owner.user && data.user.user_id !== owner.user)) {
      handleSessionExpired();
      return null;
    }
    useAuthStore.getState().setAuth(data.user, data.access_token);
    return data.access_token;
  } catch {
    if (owner.generation === useAuthStore.getState().generation) handleSessionExpired();
    return null;
  }
}

export async function silentRefreshAccessToken(owner = requestOwner()): Promise<string | null> {
  requireRequestOwner(owner);
  if (refreshInFlight?.generation === owner.generation) return refreshInFlight.task;
  const task = refreshFor(owner);
  refreshInFlight = { generation: owner.generation, task };
  try {
    return await task;
  } finally {
    if (refreshInFlight?.task === task) refreshInFlight = null;
  }
}

export function checkingRetry(owner: Owner, freshToken: string) {
  if (owner.user) requireRequestOwner(owner);
  if (useAuthStore.getState().accessToken !== freshToken) {
    throw new ApiError("登录信息已更新，请重新核对操作。", 409);
  }
  return requestOwner();
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const owner = requestOwner();
  const { token, skipAuthRefresh = false, headers, ...rest } = options;
  const finalHeaders = new Headers(headers);
  if (!finalHeaders.has("Content-Type") && !(rest.body instanceof FormData)) {
    finalHeaders.set("Content-Type", "application/json");
  }
  const effectiveToken = token === undefined ? useAuthStore.getState().accessToken : token;
  if (effectiveToken) {
    finalHeaders.set("Authorization", `Bearer ${effectiveToken}`);
  }

  const res = await fetch(`${resolveRestBase()}${path}`, {
    ...rest,
    headers: finalHeaders,
    credentials: "include",
    cache: "no-store",
  });

  if (owner.user) requireRequestOwner(owner);
  if (res.status === 401 && !skipAuthRefresh) {
    const cleanPath = path.split("?")[0];
    const read = ["GET", "HEAD"].includes((rest.method ?? "GET").toUpperCase());
    if (!AUTH_NO_REFRESH_PATHS.has(cleanPath) && (owner.user || read)) {
      const freshToken = await silentRefreshAccessToken(owner);
      if (freshToken) {
        const retryOwner = checkingRetry(owner, freshToken);
        const retryHeaders = new Headers(finalHeaders);
        retryHeaders.set("Authorization", `Bearer ${freshToken}`);
        const retryRes = await fetch(`${resolveRestBase()}${path}`, {
          ...rest,
          headers: retryHeaders,
          credentials: "include",
          cache: "no-store",
        });
        requireRequestOwner(retryOwner);
        if (retryRes.ok) {
          const data = await retryRes.json();
          requireRequestOwner(retryOwner);
          return data as T;
        }
        if (retryRes.status === 401) {
          handleSessionExpired();
        }
        throw await parseErrorResponse(retryRes);
      }
    }
  }

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  const data = await res.json();
  if (owner.user) requireRequestOwner(owner);
  return data as T;
}
