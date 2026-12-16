import { afterEach, describe, expect, it, vi } from "vitest";
import { adminRequest, exportLogsCsv } from "../adminApi";
import { API_BASE, request, resolveRestBase, WS_BASE } from "../httpClient";
import { consumeSsePost } from "../tradingAgentApi";
import { useAuthStore } from "@/stores/useAuthStore";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  useAuthStore.getState().clearAuth();
});

describe("浏览器请求路径", () => {
  it.each(["http:", "https:"])("%s 本机开发时普通请求同源，流式对话和行情连接仍直连", async (protocol) => {
    vi.stubEnv("NEXT_PUBLIC_DISABLE_API_PROXY", "");
    vi.stubGlobal("window", { location: { protocol, hostname: "localhost", host: "localhost:3000" } });
    const fetcher = vi.fn(async (_url: string, _options: RequestInit) => new Response("{}"));
    vi.stubGlobal("fetch", fetcher);
    expect(resolveRestBase()).toBe("/api/v1");
    expect(API_BASE).toMatch(/^https?:\/\//);
    expect(WS_BASE).toMatch(/^wss?:\/\//);
    await request("/test");
    await adminRequest("/admin/test");
    await exportLogsCsv();
    await consumeSsePost("/trading-agent/chat/stream", {}, null, vi.fn());
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
      "/api/v1/test", "/api/v1/admin/test", "/api/v1/admin/logs/export?limit=5000",
      API_BASE + "/trading-agent/chat/stream",
    ]);
    for (const [, options] of fetcher.mock.calls) expect(options.credentials).toBe("include");
  });

  it("续期及重试沿用同源路径和凭证", async () => {
    const user = { user_id: "one", display_name: "甲", username: "one", role: "trader" };
    useAuthStore.getState().setAuth(user, "old");
    vi.stubEnv("NEXT_PUBLIC_DISABLE_API_PROXY", "");
    vi.stubGlobal("window", { location: { protocol: "https:" } });
    const fetcher = vi.fn()
      .mockResolvedValueOnce(new Response("", { status: 401 }))
      .mockResolvedValueOnce(Response.json({ user, access_token: "renewed" }))
      .mockResolvedValueOnce(Response.json({ success: true }));
    vi.stubGlobal("fetch", fetcher);
    await expect(request("/test")).resolves.toEqual({ success: true });
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual(["/api/v1/test", "/api/v1/auth/refresh", "/api/v1/test"]);
    for (const [, options] of fetcher.mock.calls) expect(options.credentials).toBe("include");
    expect(fetcher.mock.calls[2][1].headers.get("Authorization")).toBe("Bearer renewed");
  });

  it("服务端、本地文件及显式关闭时保留直连地址", () => {
    expect(resolveRestBase()).toBe(API_BASE);
    vi.stubGlobal("window", { location: { protocol: "file:" } });
    expect(resolveRestBase()).toBe(API_BASE);
    vi.stubGlobal("window", { location: { protocol: "http:" } });
    vi.stubEnv("NEXT_PUBLIC_DISABLE_API_PROXY", "1");
    expect(resolveRestBase()).toBe(API_BASE);
  });
});

describe("服务端转发目标", () => {
  it.each([
    [" http://internal:8200/ ", "http://public:8100/api/v1", "http://internal:8200"],
    ["", " http://public:8100/api/v1/ ", "http://public:8100"],
    ["", "", "http://127.0.0.1:8000"],
  ])("内部地址 %s 和公开地址 %s", async (internal, direct, expected) => {
    vi.stubEnv("INTERNAL_API_ORIGIN", internal);
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", direct);
    vi.resetModules();
    const { default: config } = await import("../../../next.config");
    expect(await config.rewrites?.()).toEqual([
      { source: "/api/v1/:path*", destination: expected + "/api/v1/:path*" },
    ]);
  });

  it("已构建的镜像可在启动时指定服务地址，保留查询条件", async () => {
    const { NextRequest } = await import("next/server");
    const { middleware } = await import("../../middleware");
    const req = new NextRequest("http://web:3000/api/v1/review/a?day=2026-12-11&key=a%2Fb");
    vi.stubEnv("INTERNAL_API_ORIGIN", " http://internal:8200/ ");
    expect(middleware(req).headers.get("x-middleware-rewrite")).toBe(
      "http://internal:8200/api/v1/review/a?day=2026-12-11&key=a%2Fb"
    );
    vi.stubEnv("INTERNAL_API_ORIGIN", "");
    expect(middleware(req).headers.get("x-middleware-next")).toBe("1");
  });
});
