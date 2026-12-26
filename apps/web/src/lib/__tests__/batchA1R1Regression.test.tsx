import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import vm from "node:vm";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const WEB_ROOT = resolve(__dirname, "../../..");
const REPO_ROOT = resolve(WEB_ROOT, "../..");

const mockUseQuery = vi.fn();
vi.mock("@tanstack/react-query", () => ({
  useQuery: (...args: unknown[]) => mockUseQuery(...args),
  useQueryClient: () => ({
    setQueryData: vi.fn(),
    invalidateQueries: vi.fn(),
  }),
}));

vi.mock("@radix-ui/react-dialog", () => ({
  Root: ({ children }: React.PropsWithChildren) => children,
  Portal: ({ children }: React.PropsWithChildren) => children,
  Overlay: () => null,
  Content: "section",
  Title: "h2",
  Description: "p",
  Close: "button",
}));

import { RuleRetention } from "@/components/account/RuleRetention";
import { NightReview } from "@/components/alerts/NightWatch";
import { DeskSpotlightTour } from "@/components/onboarding/DeskSpotlightTour";

describe("Batch A1 R1 regression suite (P1-1 through P1-5)", () => {
  beforeEach(() => {
    vi.stubGlobal("React", React);
    vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, snapshot) => snapshot());
    useTerminalStore.setState(useTerminalStore.getInitialState());
    useAuthStore.getState().clearAuth();
    mockUseQuery.mockReset();
  });

  afterEach(() => {
    useAuthStore.getState().clearAuth();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("P1-1: workspace-sw.js redirects legacy US notification clicks to / instead of /us/options", async () => {
    const swSource = readFileSync(resolve(WEB_ROOT, "public/workspace-sw.js"), "utf8");
    const listeners = new Map<string, (event: unknown) => void>();
    const openWindow = vi.fn(async (url: string) => url);
    const focus = vi.fn(async () => {});
    const postMessage = vi.fn();
    let getClientResult: unknown = null;

    const selfMock = {
      location: { origin: "https://pgc.example" },
      addEventListener: (type: string, fn: (event: unknown) => void) => {
        listeners.set(type, fn);
      },
      clients: {
        claim: vi.fn(async () => {}),
        get: vi.fn(async () => getClientResult),
        openWindow,
      },
      registration: {
        getNotifications: vi.fn(async () => []),
        showNotification: vi.fn(async () => {}),
      },
    };

    vm.runInNewContext(swSource, { self: selfMock, URL, Response, fetch: vi.fn() });
    const onClick = listeners.get("notificationclick");
    expect(onClick).toBeTypeOf("function");

    // Case 1: originating window closed, legacy market="US" notification clicked
    const pending: Promise<unknown>[] = [];
    const close = vi.fn();
    onClick!({
      notification: {
        close,
        data: { client: "closed-tab", market: "US", ticket: "11111111-1111-4111-8111-111111111111" },
      },
      waitUntil: (p: Promise<unknown>) => pending.push(p),
    });
    await Promise.all(pending);

    expect(close).toHaveBeenCalledTimes(1);
    expect(openWindow).toHaveBeenCalledWith("/");
    expect(openWindow).not.toHaveBeenCalledWith("/us/options");
    expect(swSource).not.toContain("/us/options");

    // Case 2: originating window still open -> focus & postMessage without openWindow
    openWindow.mockClear();
    getClientResult = {
      type: "window",
      url: "https://pgc.example/",
      focus,
      postMessage,
    };
    const pending2: Promise<unknown>[] = [];
    onClick!({
      notification: {
        close: vi.fn(),
        data: { client: "live-tab", market: "CN_A", ticket: "22222222-2222-4222-8222-222222222222" },
      },
      waitUntil: (p: Promise<unknown>) => pending2.push(p),
    });
    await Promise.all(pending2);

    expect(focus).toHaveBeenCalledTimes(1);
    expect(postMessage).toHaveBeenCalledWith({
      kind: "open-inbox",
      ticket: "22222222-2222-4222-8222-222222222222",
    });
    expect(openWindow).not.toHaveBeenCalled();
  });

  it("P1-2: RuleRetention renders A-share retention only with zero US switcher or US guidance", () => {
    useAuthStore
      .getState()
      .setAuth({ user_id: "u-r1", username: "trader", display_name: "交易员", role: "trader" }, "tok-r1");
    mockUseQuery.mockReturnValue({
      isError: false,
      data: {
        version: "v1",
        market: "CN_A",
        timeline: [{ at: null, plan: "专业版", cap: 10 }],
        rules: [],
      },
      refetch: vi.fn(),
    });

    const html = renderToStaticMarkup(<RuleRetention />);
    expect(html).toContain("盯盘顺序");
    expect(html).not.toContain("美股");
    expect(html).toContain("当前没有可运行的");

    const src = readFileSync(resolve(WEB_ROOT, "src/components/account/RuleRetention.tsx"), "utf8");
    expect(src).not.toContain('"US"');
    expect(src).not.toContain("us-rules");
    expect(src).not.toContain("us-night");
    expect(src).not.toContain("两个市场分别排序");
  });

  it("P1-3: /about removes #us-options workbench section and DeskSpotlightTour removes US options copy", () => {
    const landing = readFileSync(resolve(WEB_ROOT, "src/components/about/AboutLandingPage.tsx"), "utf8");
    const sections = readFileSync(resolve(WEB_ROOT, "src/components/about/AboutSections.tsx"), "utf8");
    const aboutPage = readFileSync(resolve(WEB_ROOT, "src/app/about/page.tsx"), "utf8");

    expect(landing).not.toContain("us-options");
    expect(landing).not.toContain("美股期权");
    expect(sections).not.toContain('id="us-options"');
    expect(sections).not.toContain("UsOptionsGexChartWidget");
    expect(sections).not.toContain("美股期权");
    expect(aboutPage).not.toContain("美股期权");

    useTerminalStore.setState({ navMode: "classic", onboardingStage: "tour", onboardingStep: 0 });
    const tourHtml = renderToStaticMarkup(<DeskSpotlightTour />);
    expect(tourHtml).toContain("经典左侧导航栏");
    expect(tourHtml).not.toContain("美股期权");
    expect(tourHtml).toContain("看盘");
    expect(tourHtml).toContain("复盘");
  });

  it("P1-4: AlertInbox drops unreachable US NightWatch branch while NightReview stays exported for AbsenceArchive", () => {
    const inboxSrc = readFileSync(resolve(WEB_ROOT, "src/components/alerts/AlertInbox.tsx"), "utf8");
    const archiveSrc = readFileSync(resolve(WEB_ROOT, "src/components/alerts/AbsenceArchive.tsx"), "utf8");

    expect(inboxSrc).not.toContain("NightWatch");
    expect(inboxSrc).not.toContain('market === "US"');
    expect(typeof NightReview).toBe("function");
    expect(archiveSrc).toContain("NightReview");
  });

  it("P1-5: E2E suites drop deleted US switcher and /us/* 200 assertions while preserving A-share checks", () => {
    const t2 = readFileSync(
      resolve(REPO_ROOT, "tests/e2e/tier2/test_t2_u3_u4_ui_copilot_ledger.py"),
      "utf8"
    );
    const runner = readFileSync(resolve(REPO_ROOT, "tests/e2e/browser/run_browser_e2e.mjs"), "utf8");
    const device = readFileSync(resolve(REPO_ROOT, "tests/e2e/journeys/device.py"), "utf8");
    const lifecycle = readFileSync(resolve(REPO_ROOT, "tests/e2e/journeys/lifecycle.py"), "utf8");

    expect(t2).not.toMatch(/for route in \("\/us\/flow", "\/us\/lab"\)[\s\S]{0,160}status_code == 200/);
    expect(t2).not.toContain('_run_browser("us_options_desk")');
    expect(t2).not.toContain('_run_browser("us_flow_radar")');
    expect(t2).not.toContain('_run_browser("us_lab_and_ledger")');
    expect(runner).not.toContain('clickByText("header button", "美股")');
    expect(runner).toContain('"/screener"');
    expect(runner).toContain('"/review"');
    expect(device).not.toContain('d.btn("美股").click()');
    expect(lifecycle).not.toContain('d.btn("美股").click()');
  });
});
