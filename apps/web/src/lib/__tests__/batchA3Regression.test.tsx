import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CN_ACT_DESTINATIONS, CN_FLIGHT_ACTS, resolveCnAct } from "@/components/layout/flightDeckModel";
import { MOBILE_MORE_LINKS, MOBILE_PRIMARY_TABS } from "@/components/layout/PrimaryNavRail";
import { PANORAMA_TAB_DEFS } from "@/components/theme/MarketPanoramaWorkspace";
import { AgentWarRoomWorkspace } from "@/components/agent/AgentWarRoomWorkspace";
import { DeductionWorkspace } from "@/components/deduction/DeductionWorkspace";
import { TradeWorkspace } from "@/components/trade/TradeWorkspace";
import { QuickStockNotes } from "@/components/shared/QuickStockNotes";
import { buildLegacyRedirectUrl, legacyAgentRedirectUrl, legacyReviewRedirectUrl } from "@/lib/legacyRoute";
import { VIEW_TO_PATH } from "@/lib/routes";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { ReadingPosition } from "@/stores/readingPosition";

const navMock = vi.hoisted(() => ({
  redirect: vi.fn((url: string) => {
    throw new Error(`NEXT_REDIRECT:${url}`);
  }),
  search: "",
  pathname: "/",
}));

vi.mock("next/navigation", () => ({
  redirect: navMock.redirect,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => navMock.pathname,
  useSearchParams: () => new URLSearchParams(navMock.search),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

const WEB_SRC = resolve(__dirname, "../..");

function* walkProdSource(dir = ""): Generator<string> {
  for (const entry of readdirSync(join(WEB_SRC, dir), { withFileTypes: true })) {
    const rel = dir ? `${dir}/${entry.name}` : entry.name;
    if (entry.name === "__tests__" || /\.test\./.test(entry.name)) continue;
    if (entry.isDirectory()) yield* walkProdSource(rel);
    else if (/\.(?:tsx?|css)$/.test(entry.name)) yield rel;
  }
}

describe("Batch A3 regression: 12->6 CN workbench consolidation, 6 redirects & heavy-shell removal", () => {
  let client: QueryClient;

  beforeEach(() => {
    vi.stubGlobal("React", React);
    vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
    navMock.redirect.mockClear();
    navMock.search = "";
    navMock.pathname = "/";
    client = new QueryClient();
    useTerminalStore.setState({ ...useTerminalStore.getInitialState(), places: new ReadingPosition() });
    useAuthStore.getState().clearAuth();
  });

  afterEach(() => {
    client.clear();
    useAuthStore.getState().clearAuth();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("redirects all 6 retired A-share routes while preserving query params accurately", async () => {
    const planPage = (await import("@/app/(terminal)/plan/page")).default;
    const echelonPage = (await import("@/app/(terminal)/echelon/page")).default;
    const atlasPage = (await import("@/app/(terminal)/atlas/page")).default;
    const intelPage = (await import("@/app/(terminal)/intel/page")).default;
    const researchPage = (await import("@/app/(terminal)/research/page")).default;
    const replayPage = (await import("@/app/(terminal)/replay/page")).default;

    await expect(planPage({ searchParams: Promise.resolve({ symbol: "600519.SH", day: "2026-12-04" }) })).rejects.toThrow(
      "NEXT_REDIRECT:/trade?tab=plan&symbol=600519.SH&day=2026-12-04"
    );
    await expect(echelonPage({ searchParams: Promise.resolve({ tab: "safety" }) })).rejects.toThrow(
      "NEXT_REDIRECT:/theme?panel=echelon&tab=safety"
    );
    await expect(
      atlasPage({ searchParams: Promise.resolve({ track: "humanoid_robot", part: "motor" }) })
    ).rejects.toThrow("NEXT_REDIRECT:/theme?panel=atlas&track=humanoid_robot&part=motor");
    await expect(intelPage({ searchParams: Promise.resolve({ tab: "kol", q: "芯片" }) })).rejects.toThrow(
      "NEXT_REDIRECT:/agent?tab=kol&q=%E8%8A%AF%E7%89%87"
    );
    await expect(intelPage({ searchParams: Promise.resolve({}) })).rejects.toThrow("NEXT_REDIRECT:/agent?tab=feed");
    await expect(researchPage({ searchParams: Promise.resolve({ symbol: "600519.SH" }) })).rejects.toThrow(
      "NEXT_REDIRECT:/?symbol=600519.SH"
    );
    await expect(researchPage({ searchParams: Promise.resolve({}) })).rejects.toThrow("NEXT_REDIRECT:/");
    await expect(replayPage({ searchParams: Promise.resolve({ symbol: "600519.SH" }) })).rejects.toThrow(
      "NEXT_REDIRECT:/?symbol=600519.SH"
    );
    await expect(replayPage({ searchParams: Promise.resolve({}) })).rejects.toThrow("NEXT_REDIRECT:/");

    expect(buildLegacyRedirectUrl("replay", { focus: "300502.SZ" })).toBe("/?symbol=300502.SZ");
    for (const retiredMode of ["study", "library", "methods", "memory"]) {
      expect(legacyAgentRedirectUrl({ mode: retiredMode })).toBe("/agent");
    }
    expect(legacyReviewRedirectUrl({ tab: "ledger" })).toBe("/trade");
    expect(legacyReviewRedirectUrl({ tab: "clips" })).toBe("/review");
  });

  it("aligns the 6 core workbenches: /theme 4 tabs, /agent 4 tabs, /review 3 tabs, /trade 4 tabs (plan default) & 4-act FlightDeck", () => {
    expect(Object.keys(VIEW_TO_PATH)).toEqual(["watch", "theme", "screener", "agent", "review", "trade"]);
    expect(PANORAMA_TAB_DEFS.map((t) => [t.key, t.label])).toEqual([
      ["mainline", "主线热力与榜单"],
      ["subtheme", "细分对标与潜伏"],
      ["echelon", "连板梯队与异动"],
      ["atlas", "产业全景"],
    ]);

    expect(CN_FLIGHT_ACTS.map((a) => [a.id, a.time, a.label])).toEqual([
      ["auction", "08:45", "早盘"],
      ["watch", "09:30", "盘中"],
      ["research", "策略", "选股与 AI"],
      ["review", "15:00", "盘后"],
    ]);
    expect(CN_ACT_DESTINATIONS.auction.map(([, , h]) => h)).toEqual([
      "/trade?tab=plan", "/screener?mode=auction", "/agent?tab=briefs",
    ]);
    expect(CN_ACT_DESTINATIONS.watch.map(([, , h]) => h)).toEqual(["/", "/?panel=overview", "/theme"]);
    expect(CN_ACT_DESTINATIONS.research.map(([, , h]) => h)).toEqual([
      "/screener?mode=radar", "/screener?mode=evolution", "/agent?tab=picks",
    ]);
    expect(CN_ACT_DESTINATIONS.review.map(([, , h]) => h)).toEqual([
      "/review", "/review?tab=hotmoney", "/trade?tab=positions",
    ]);
    expect(resolveCnAct("trade", "tab=plan")).toEqual({ act: "auction" });
    expect(resolveCnAct("trade", "tab=positions")).toEqual({ act: "review" });

    expect(MOBILE_PRIMARY_TABS.map((t) => [t.shortLabel, t.href])).toEqual([
      ["看盘", "/"],
      ["全景", "/theme"],
      ["选股", "/screener"],
      ["计划账本", "/trade"],
    ]);
    expect(MOBILE_MORE_LINKS.map((t) => t.label)).toEqual([
      "AI 情报室", "盘后复盘", "09:25 竞价", "连板梯队", "产业全景", "K 线练盘", "个人中心",
    ]);

    // /agent: 4 tabs
    const agentHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <AgentWarRoomWorkspace />
      </QueryClientProvider>
    );
    expect(agentHtml.match(/role="tab"/g)).toHaveLength(4);
    expect(agentHtml).toMatch(/今日精选.*每日简报.*催化快讯.*选手热议/);

    // /review: 3 tabs
    const reviewHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <DeductionWorkspace />
      </QueryClientProvider>
    );
    expect(reviewHtml.match(/role="tab"/g)).toHaveLength(3);
    expect(reviewHtml).toMatch(/复盘简报.*信号复盘.*游资龙虎榜/);

    // /trade: 4 tabs with 今日预案 selected by default
    useAuthStore.getState().setAuth(
      { user_id: "u1", username: "trader", display_name: "测试", role: "trader" },
      "tok"
    );
    client.setQueryData(["trade-journal", "u1", "actual", "main"], {
      account: "actual", revision: 1, as_of: null, daily: {}, plans: [], fills: [],
      cost: 0, unrealized: 0, realized: 0, fees_missing: 0, positions: [],
    });
    const tradeHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TradeWorkspace />
      </QueryClientProvider>
    );
    const tradeTabs = tradeHtml.split('aria-label="计划与账本"')[1].split("</div>")[0];
    expect(tradeTabs.match(/role="tab"/g)).toHaveLength(4);
    expect(tradeTabs).toMatch(/aria-selected="true"[^>]*><span>今日预案/);
    expect(tradeTabs).toMatch(/今日预案.*持仓.*成交.*统计与复盘/);

    // Lightweight QuickStockNotes renders cleanly for / and /trade?tab=plan
    const notesHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <QuickStockNotes symbol="600519.SH" name="贵州茅台" collapsible />
      </QueryClientProvider>
    );
    expect(notesHtml).toContain("个股便签");
  });

  it("completely removes heavy retired shells and leaves zero imports or references in production source", () => {
    for (const removed of [
      "components/deduction/ForumClipWorkspace.tsx",
      "components/deduction/AuthorRecords.tsx",
      "components/deduction/PositionSlotTracker.tsx",
      "components/deduction/TradeMirrorLedger.tsx",
      "components/echelon/SectorTreemapChart.tsx",
      "components/intel/MarketIntelWorkspace.tsx",
      "components/replay/ReplayWorkspace.tsx",
      "components/research/StockResearch.tsx",
      "components/research/DatedResearch.tsx",
      "components/research/SelectionBubble.tsx",
      "components/research/library/PersonalSpace.tsx",
      "components/research/tasks/TaskDesk.tsx",
      "components/workstation/RelatedStudies.tsx",
      "hooks/useStudy.ts",
      "hooks/useResearchPreferences.ts",
      "stores/researchBridge.ts",
      "stores/researchDrafts.ts",
    ]) {
      expect(existsSync(join(WEB_SRC, removed)), `${removed} must be deleted`).toBe(false);
    }

    const leaks: string[] = [];
    const forbiddenRe =
      /\b(?:ForumClipWorkspace|PositionSlotTracker|TradeMirrorLedger|ReplayWorkspace|SectorTreemapChart|MarketIntelWorkspace|StockResearch|DatedResearch|PersonalSpace|TaskDesk|SelectionBubble|RelatedStudies)\b/;
    for (const rel of walkProdSource()) {
      const raw = readFileSync(join(WEB_SRC, rel), "utf8");
      if (forbiddenRe.test(raw)) {
        leaks.push(rel);
      }
    }
    expect(leaks).toEqual([]);
  });
});
