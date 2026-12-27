import {
  applyRestoredAuth,
  invalidateRestoredAuth,
  isPeerAuthCompatible,
  setSessionHint,
  useAuthStore,
} from "@/stores/useAuthStore";
import type { AuthUser } from "@/types/core";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") || "http://localhost:8000/api/v1";

export const WS_BASE = process.env.NEXT_PUBLIC_WS_BASE_URL?.replace(/\/$/, "") || "ws://localhost:8000/ws/v1";

type BrowserLocation = Pick<Location, "protocol" | "host" | "hostname">;
const isLocalHost = (name: string) => ["localhost", "127.0.0.1", "[::1]", "::1"].includes(name.toLowerCase());

function publicOrigin(configured: string, loc?: BrowserLocation) {
  const page = loc ?? (typeof window !== "undefined" ? window.location : undefined);
  if (!page?.hostname || !["http:", "https:"].includes(page.protocol) || isLocalHost(page.hostname)) return;
  if (!configured.trim()) return page;
  try {
    const base = new URL(configured, page.protocol + "//" + page.host);
    if (isLocalHost(base.hostname)) return page;
  } catch {
    // Preserve explicit nonstandard overrides.
  }
}

export function resolveWsBase(configured = WS_BASE, loc?: BrowserLocation): string {
  const page = publicOrigin(configured, loc);
  return page ? (page.protocol === "https:" ? "wss://" : "ws://") + page.host + "/ws/v1" : configured.replace(/\/+$/, "");
}

export function resolveStreamBase(configured = API_BASE, loc?: BrowserLocation): string {
  return publicOrigin(configured, loc) ? "/api/v1" : configured.replace(/\/+$/, "");
}

export function resolveRestBase(): string {
  if (typeof window === "undefined" || process.env.NEXT_PUBLIC_DISABLE_API_PROXY === "1") return API_BASE;
  const protocol = window.location?.protocol;
  return protocol === "http:" || protocol === "https:" ? "/api/v1" : API_BASE;
}

export class ApiError extends Error {
  status: number;
  retryAfter?: number;
  reason?: string;
  code?: string;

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

const AUTH_RESTORE_PATHS = new Set(["/auth/refresh", "/auth/me"]);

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

export async function parseErrorResponse(res: Response, owner: Owner, token?: string | null): Promise<ApiError> {
  let reason: string | undefined;
  let code: string | undefined;
  let detail = `操作失败 (${res.status})`;
  try {
    const errBody = await res.json();
    if (errBody?.detail !== undefined && errBody?.detail !== null) {
      detail = formatApiErrorDetail(errBody.detail, res.status);
      if (typeof errBody.detail.reason === "string") reason = errBody.detail.reason;
      if (typeof errBody.detail.code === "string") code = errBody.detail.code;
    }
  } catch {
    // ignore non-JSON error body
  }
  const retryAfter = parseRetryAfterSeconds(res, detail);
  const error = new ApiError(detail, res.status, retryAfter);
  error.reason = reason;
  error.code = code ?? reason;
  if (res.status === 403 && reason === "PASSWORD_CHANGE_REQUIRED") {
    markPasswordRequired(owner, token);
  }
  return error;
}

function markPasswordRequired(owner: Owner, token?: string | null) {
  const session = useAuthStore.getState();
  if (!session.authUser || session.generation !== owner.generation || session.accessToken !== token) return;
  if (!session.authUser.must_change_password) {
    useAuthStore.setState({ authUser: { ...session.authUser, must_change_password: true } });
  }
}

// A policy close can have other causes. Confirm the current account before redirecting.
export async function checkSocketPasswordRequirement() {
  const owner = requestOwner();
  const token = useAuthStore.getState().accessToken;
  if (!owner.user || !token) return;
  try {
    const { user } = await request<{ user: AuthUser }>("/auth/me", { token });
    if (user.user_id === owner.user && user.must_change_password) markPasswordRequired(owner, token);
  } catch {
    // A failed check alone is not evidence of a pending password change.
  }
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
    if (!applyRestoredAuth(data.user, data.access_token, owner.generation)) {
      return null;
    }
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

  const cleanPath = path.split("?")[0];
  const isAuthRestore = AUTH_RESTORE_PATHS.has(cleanPath);

  if (owner.user || isAuthRestore) requireRequestOwner(owner);
  if (res.status === 401 && !skipAuthRefresh) {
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
        throw await parseErrorResponse(retryRes, retryOwner, freshToken);
      }
    }
  }

  if (!res.ok) {
    throw await parseErrorResponse(res, owner, effectiveToken);
  }
  const data = await res.json();
  if (owner.user || isAuthRestore) requireRequestOwner(owner);
  if (isAuthRestore) {
    const restoredUser = (data as { user?: AuthUser } | null | undefined)?.user;
    if (restoredUser && !isPeerAuthCompatible(restoredUser)) {
      invalidateRestoredAuth();
      throw new ApiError("账户已切换，本次操作已停止，请核对当前账户。", 409);
    }
  }
  return data as T;
}
