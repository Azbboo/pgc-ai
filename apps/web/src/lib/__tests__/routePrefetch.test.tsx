import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearQueriesOnUserChange } from "@/components/providers/QueryProvider";
import { useRoutePrefetch } from "@/hooks/useRoutePrefetch";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { RollingDayPulse } from "@/types/terminal";
import { prefetchRouteData } from "../routePrefetch";
import { ladderQuery } from "../workspaceQueries";

const router = vi.hoisted(() => ({ prefetch: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const date = "2026-12-11";
let client: QueryClient;
const send = vi.fn(async () => Response.json({
  trade_date: date, sectors: [], selected_strategy: { strategy_id: "opportunities" },
}));
function login() {
  useAuthStore.getState().setAuth({ user_id: "member", username: "test", display_name: "样本", role: "member" }, "test");
}
function mount(href: string) {
  let handlers!: ReturnType<typeof useRoutePrefetch>;
  function Probe() {
    handlers = useRoutePrefetch(href);
    return null;
  }
  renderToStaticMarkup(<QueryClientProvider client={client}><Probe /></QueryClientProvider>);
  return handlers;
}
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("React", React);
  vi.stubGlobal("fetch", send);
  client = new QueryClient();
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), rollingDays: [{ iso: date } as RollingDayPulse], dayIdx: 0 });
});
afterEach(() => {
  client.clear();
  useAuthStore.getState().clearAuth();
  vi.clearAllMocks();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("导航意图", () => {
  it("略过短暂停留、失焦和触摸，悬停与聚焦共用一次延时", async () => {
    const link = mount("/theme?panel=echelon");
    link.onPointerEnter({ pointerType: "mouse" });
    vi.advanceTimersByTime(79);
    link.onMouseLeave();
    link.onFocus();
    link.onBlur();
    link.onPointerEnter({ pointerType: "touch" });
    link.onFocus();
    vi.advanceTimersByTime(100);
    expect(router.prefetch).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
    link.onPointerEnter({ pointerType: "mouse" });
    vi.advanceTimersByTime(60);
    link.onFocus();
    await vi.advanceTimersByTimeAsync(20);
    expect(router.prefetch).toHaveBeenCalledExactlyOnceWith("/theme?panel=echelon");
    expect(client.getQueryData(["echelon", "board-ladder", date])).toMatchObject({ trade_date: date });
    await client.fetchQuery(ladderQuery(date));
    expect(send).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["/theme", ["theme", "board", "CONCEPT", "resonance", "all", "", ""]],
    ["/review", ["review", "cycle", date]],
    ["/screener", ["screener", "arena", "opportunities", "", "", "", ""]],
    ["/screener?mode=radar", ["screener", "arena", "opportunities", "", "", "", ""]],
    ["/screener?mode=auction", ["auction", "matrix", "", "all", null]],
    ["/screener?mode=evolution", ["screener", "evolution"]],
    ["/agent", ["agent", "briefings", "member"]],
    ["/agent?tab=briefs", ["agent", "briefings", "member"]],
    ["/agent?tab=feed", ["intel", "feed", "ALL", ""]],
    ["/agent?tab=kol", ["intel", "kol", "member", "rankings", 3, false]],
    ["/trade", ["today-plan-desk", "member", null]],
    ["/trade?tab=plan", ["today-plan-desk", "member", null]],
    ["/trade?tab=positions", ["trade-journal", "member", "actual", "main"]],
  ] as const)("键盘停留后按页面默认参数加载 %s", async (href, key) => {
    login();
    mount(href).onFocus();
    await vi.advanceTimersByTimeAsync(80);
    expect(router.prefetch).toHaveBeenCalledWith(href);
    expect(client.getQueryState(key)?.status).toBe("success");
    if (href === "/theme") expect(client.getQueryData(key)).toMatchObject({ pages: [{ trade_date: date }] });
    if (href.includes("evolution")) expect(client.getQueryState(["signals/performance", 45])).toBeDefined();
  });

  it("访客只预取公开简报、快讯和热议，重复悬停共用简报", async () => {
    for (const href of ["/agent?tab=briefs", "/agent?tab=feed&q=芯片", "/agent?tab=kol"]) mount(href).onFocus();
    await vi.advanceTimersByTimeAsync(80);
    expect(send).toHaveBeenCalledTimes(3);
    expect(client.getQueryState(["agent", "briefings", null])?.status).toBe("success");
    expect(client.getQueryState(["intel", "feed", "ALL", "芯片"])?.status).toBe("success");
    expect(client.getQueryState(["intel", "kol", null, "rankings", 3, false])?.status).toBe("success");
    for (const [, init] of send.mock.calls as unknown as [string, RequestInit][]) {
      expect(new Headers(init.headers).has("Authorization")).toBe(false);
    }
  });

  it.each(["guest", "privacyMode", "hideSymbols", "hideResearch", "logout"] as const)(
    "%s 在等待期间生效，绝不请求个人账本", (flag) => {
      if (flag !== "guest") login();
      mount("/trade?tab=positions").onPointerEnter({ pointerType: "mouse" });
      if (flag === "logout") useAuthStore.getState().clearAuth();
      else if (flag !== "guest") useTerminalStore.setState({ [flag]: true });
      vi.advanceTimersByTime(80);
      prefetchRouteData(client, "/trade?tab=plan");
      if (flag === "privacyMode" || flag === "hideSymbols" || flag === "hideResearch") {
        prefetchRouteData(client, "/agent");
        prefetchRouteData(client, "/agent?tab=feed");
      }
      expect(send).not.toHaveBeenCalled();
      expect(client.getQueryCache().getAll()).toHaveLength(0);
    }
  );

  it("同一账本请求只发一次，切换用户立即清空", async () => {
    login();
    const stop = clearQueriesOnUserChange(client);
    try {
      prefetchRouteData(client, "/trade?tab=positions");
      prefetchRouteData(client, "/trade?tab=fills");
      await vi.advanceTimersByTimeAsync(1);
      prefetchRouteData(client, "/trade?tab=positions");
      expect(send).toHaveBeenCalledTimes(1);
      expect(send.mock.calls[0]).toEqual([expect.stringContaining("/user/trades?account=actual&book_id=main"), expect.anything()]);
      useAuthStore.getState().clearAuth();
      expect(client.getQueryCache().getAll()).toHaveLength(0);
    } finally {
      stop();
    }
  });

  it("早盘窗口内 /screener 统一确定性预取雷达，显式 mode=auction 才预取竞价矩阵", () => {
    vi.setSystemTime(new Date("2026-12-11T09:20:00+08:00"));
    prefetchRouteData(client, "/screener");
    expect(client.getQueryState(["screener", "arena", "opportunities", "", "", "", ""])).toBeDefined();
    expect(client.getQueryState(["auction", "matrix", "", "all", null])).toBeUndefined();
    prefetchRouteData(client, "/screener?mode=auction");
    expect(client.getQueryState(["auction", "matrix", "", "all", null])).toBeDefined();
  });

  it("省流时只预热路由", () => {
    vi.stubGlobal("navigator", { connection: { saveData: true } });
    mount("/theme").onFocus();
    vi.advanceTimersByTime(80);
    expect(router.prefetch).toHaveBeenCalledWith("/theme");
    expect(send).not.toHaveBeenCalled();
  });

  it("全站展示文案统一", () => {
    const root = resolve(__dirname, "../..");
    const files = readdirSync(root, { recursive: true, encoding: "utf8" })
      .filter((name) => !/__tests__|\.test\./.test(name) && /\.(tsx?|jsx?|css|mdx?)$/.test(name));
    expect(files.filter((file) => /作战池|全屏盯盘/.test(readFileSync(resolve(root, file), "utf8")))).toEqual([]);
  });
});
