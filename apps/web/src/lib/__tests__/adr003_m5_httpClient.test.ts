import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const memoryStorage = new Map<string, string>();
if (typeof globalThis.localStorage === "undefined") {
  Object.defineProperty(globalThis, "localStorage", {
    value: {
      getItem: (k: string) => memoryStorage.get(k) ?? null,
      setItem: (k: string, v: string) => {
        memoryStorage.set(k, v);
      },
      removeItem: (k: string) => {
        memoryStorage.delete(k);
      },
      clear: () => {
        memoryStorage.clear();
      },
    },
    configurable: true,
  });
}

import { ApiError, formatApiErrorDetail, registerSessionHandlers, request } from "../httpClient";
import { hasSessionHint, useAuthStore } from "@/stores/useAuthStore";

describe("httpClient ADR-003 silent refresh & 429 Retry-After", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    memoryStorage.clear();
    useAuthStore.getState().clearAuth();
    registerSessionHandlers(null);
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    registerSessionHandlers(null);
    vi.restoreAllMocks();
  });

  it("deduplicates concurrent 401s with single-flight /auth/refresh and retries once", async () => {
    useAuthStore.getState().setAuth(
      { user_id: "u1", username: "trader", display_name: "游资甲", role: "trader" },
      "expired-token"
    );

    let refreshCount = 0;
    const authHeadersSeen: Array<string | null> = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const reqHeaders = new Headers(init?.headers);
      if (url.endsWith("/auth/refresh")) {
        refreshCount += 1;
        await new Promise((r) => setTimeout(r, 15));
        return new Response(
          JSON.stringify({
            access_token: "fresh-token-123",
            user: { user_id: "u1", username: "trader", display_name: "游资甲", role: "trader", plan_code: "pro" },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      const authHeader = reqHeaders.get("Authorization");
      authHeadersSeen.push(authHeader);
      if (authHeader === "Bearer expired-token") {
        return new Response(JSON.stringify({ detail: "expired" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ ok: true, path: url }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    const [r1, r2] = await Promise.all([
      request<{ ok: boolean }>("/account/profile", { token: "expired-token" }),
      request<{ ok: boolean }>("/account/membership", { token: "expired-token" }),
    ]);

    expect(r1.ok).toBe(true);
    expect(r2.ok).toBe(true);
    expect(refreshCount).toBe(1);
    expect(useAuthStore.getState().accessToken).toBe("fresh-token-123");
    expect(useAuthStore.getState().authUser?.plan_code).toBe("pro");
    expect(hasSessionHint()).toBe(true);
    expect(authHeadersSeen.filter((h) => h === "Bearer fresh-token-123")).toHaveLength(2);
  });

  it("invokes session expired handler and throws ApiError when refresh fails", async () => {
    useAuthStore.getState().setAuth(
      { user_id: "u2", username: "trader2", display_name: "游资乙", role: "trader" },
      "bad-token"
    );
    const expiredSpy = vi.fn(() => {
      useAuthStore.getState().clearAuth();
    });
    registerSessionHandlers(expiredSpy);

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        return new Response(JSON.stringify({ detail: "会话已失效" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ detail: "未授权" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    await expect(request("/account/profile", { token: "bad-token" })).rejects.toMatchObject({
      status: 401,
    });
    expect(expiredSpy).toHaveBeenCalledTimes(1);
    expect(useAuthStore.getState().authUser).toBeNull();
    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(hasSessionHint()).toBe(false);
  });

  it("never triggers silent refresh on /auth/login or when skipAuthRefresh is true", async () => {
    let refreshCount = 0;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith("/auth/refresh")) refreshCount += 1;
      return new Response(JSON.stringify({ detail: "用户名或密码错误" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    await expect(
      request("/auth/login", { method: "POST", body: JSON.stringify({ username: "a", password: "b" }) })
    ).rejects.toBeInstanceOf(ApiError);
    await expect(request("/account/profile", { skipAuthRefresh: true })).rejects.toBeInstanceOf(ApiError);
    expect(refreshCount).toBe(0);
  });

  it("parses Retry-After header and fallback seconds on HTTP 429", async () => {
    globalThis.fetch = vi.fn(async () => {
      return new Response(JSON.stringify({ detail: "登录失败次数过多，请稍后再试" }), {
        status: 429,
        headers: { "Content-Type": "application/json", "Retry-After": "45" },
      });
    }) as typeof fetch;

    try {
      await request("/auth/login", { method: "POST" });
      expect.unreachable("should throw");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      expect((err as ApiError).status).toBe(429);
      expect((err as ApiError).retryAfter).toBe(45);
    }

    globalThis.fetch = vi.fn(async () => {
      return new Response(JSON.stringify({ detail: "登录失败次数过多，请在 30 秒后再试" }), {
        status: 429,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    try {
      await request("/auth/login", { method: "POST" });
      expect.unreachable("should throw");
    } catch (err) {
      expect((err as ApiError).retryAfter).toBe(30);
    }
  });

  it("normalizes lowercase authorization and Headers instances cleanly on 401 retry", async () => {
    const seenAuthHeaders: Array<string | null> = [];
    const seenCustomHeaders: Array<string | null> = [];

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        return new Response(
          JSON.stringify({
            access_token: "fresh-tok",
            user: { user_id: "u3", username: "trader3", display_name: "游资丙", role: "trader" },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      const reqHeaders = new Headers(init?.headers);
      const auth = reqHeaders.get("Authorization");
      seenAuthHeaders.push(auth);
      seenCustomHeaders.push(reqHeaders.get("x-custom"));
      if (auth !== "Bearer fresh-tok") {
        return new Response(JSON.stringify({ detail: "stale" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    const r1 = await request<{ ok: boolean }>("/account/profile", {
      token: null,
      headers: { authorization: "Bearer stale-lower", "x-custom": "keep-1" } as HeadersInit,
    });
    expect(r1.ok).toBe(true);

    useAuthStore.getState().clearAuth();
    const r2 = await request<{ ok: boolean }>("/account/membership", {
      token: null,
      headers: new Headers({ authorization: "Bearer stale-headers", "x-custom": "keep-2" }),
    });
    expect(r2.ok).toBe(true);

    expect(seenAuthHeaders).toEqual([
      "Bearer stale-lower",
      "Bearer fresh-tok",
      "Bearer stale-headers",
      "Bearer fresh-tok",
    ]);
    expect(seenCustomHeaders).toEqual(["keep-1", "keep-1", "keep-2", "keep-2"]);
  });

  it("invokes onSessionExpired exactly once when 3 concurrent 401 callers hit failing /auth/refresh", async () => {
    useAuthStore.getState().setAuth(
      { user_id: "u4", username: "trader4", display_name: "游资丁", role: "trader" },
      "expired-tok"
    );
    const expiredSpy = vi.fn(() => {
      useAuthStore.getState().clearAuth();
    });
    registerSessionHandlers(expiredSpy);

    let refreshCount = 0;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith("/auth/refresh")) {
        refreshCount += 1;
        await new Promise((r) => setTimeout(r, 15));
        return new Response(JSON.stringify({ detail: "会话已失效" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ detail: "未授权" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    const results = await Promise.allSettled([
      request("/account/profile", { token: "expired-tok" }),
      request("/account/membership", { token: "expired-tok" }),
      request("/account/sessions", { token: "expired-tok" }),
    ]);

    expect(refreshCount).toBe(1);
    expect(expiredSpy).toHaveBeenCalledTimes(1);
    for (const r of results) {
      expect(r.status).toBe("rejected");
      if (r.status === "rejected") {
        expect(r.reason).toBeInstanceOf(ApiError);
        expect((r.reason as ApiError).status).toBe(401);
      }
    }
  });

  it("formats FastAPI 422 validation error arrays and objects cleanly without [object Object]", async () => {
    globalThis.fetch = vi.fn(async () => {
      return new Response(
        JSON.stringify({
          detail: [
            { loc: ["body", "threshold"], msg: "Input should be greater than 0", type: "greater_than" },
            { loc: ["body", "symbol"], msg: "String should have at least 1 character", type: "string_too_short" },
          ],
        }),
        { status: 422, headers: { "Content-Type": "application/json" } }
      );
    }) as typeof fetch;

    try {
      await request("/monitor/rules", { method: "POST" });
      expect.unreachable("should throw");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      const msg = (err as ApiError).message;
      expect(msg).not.toContain("[object Object]");
      expect(msg).toContain("参数校验未通过");
      expect(msg).toContain("threshold");
    }

    expect(formatApiErrorDetail({ msg: "自定义错误说明" }, 400)).toBe("自定义错误说明");
    expect(formatApiErrorDetail({ unknown: 1 }, 400)).not.toContain("[object Object]");
  });
});
