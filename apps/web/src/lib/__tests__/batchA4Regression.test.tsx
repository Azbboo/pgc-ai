import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { config as middlewareConfig, middleware } from "@/middleware";
import AdminLayout from "@/app/admin/layout";
import PrivacyPage from "@/app/privacy/page";
import TermsPage from "@/app/terms/page";
import { AboutLandingPage } from "@/components/about/AboutLandingPage";
import { ADMIN_NAV_ITEMS, AdminSidebar, isAdminNavActive } from "@/components/admin/AdminSidebar";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const navMock = vi.hoisted(() => ({
  pathname: "/admin",
  search: "",
  replace: vi.fn(),
  push: vi.fn(),
  effects: [] as Array<() => void | (() => void)>,
  useStateOverride: null as ((init: unknown) => [unknown, (v: unknown) => void] | null) | null,
}));

vi.mock("react", async () => {
  const actual = await vi.importActual<typeof import("react") & { default: typeof import("react") }>("react");
  const patchedUseState = ((init: unknown) => {
    const hit = navMock.useStateOverride?.(init);
    return hit ?? actual.useState(init as never);
  }) as typeof actual.useState;
  return {
    ...actual,
    default: actual.default,
    useState: patchedUseState,
    useEffect: (fn: () => void | (() => void)) => {
      navMock.effects.push(fn);
    },
  };
});

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: navMock.replace, push: navMock.push, prefetch: vi.fn() }),
  usePathname: () => navMock.pathname,
  useSearchParams: () => new URLSearchParams(navMock.search),
}));

const WEB_SRC = resolve(__dirname, "../..");

function collectAdminPages(dir: string, prefix = ""): string[] {
  const found: string[] = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      found.push(...collectAdminPages(full, prefix ? `${prefix}/${entry.name}` : entry.name));
    } else if (entry.name === "page.tsx") {
      found.push(prefix ? `/admin/${prefix}` : "/admin");
    }
  }
  return found.sort();
}

describe("Batch A4 regression: /about A-share SaaS, legal copy, 7 admin modules & 10 legacy 307 redirects", () => {
  beforeEach(() => {
    vi.stubGlobal("React", React);
    vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
    navMock.pathname = "/admin";
    navMock.search = "";
    navMock.replace.mockClear();
    navMock.push.mockClear();
    navMock.effects = [];
    navMock.useStateOverride = null;
    useTerminalStore.setState(useTerminalStore.getInitialState());
    useAuthStore.getState().clearAuth();
  });

  afterEach(() => {
    navMock.useStateOverride = null;
    useAuthStore.getState().clearAuth();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("emits single-hop same-origin HTTP 307 redirects for all 10 retired /admin/* routes and keeps /admin/data/universe 404", () => {
    const cases: Array<[string, string]> = [
      ["/admin/activity?days=30", "/admin?tab=activity&days=30"],
      ["/admin/membership?page=2", "/admin/users?tab=plans&page=2"],
      ["/admin/membership?tab=codes&status=ACTIVE", "/admin/users?tab=codes&status=ACTIVE"],
      ["/admin/membership?tab=ledger&user_id=u42", "/admin/users?tab=ledger&user_id=u42"],
      ["/admin/ai-usage?days=7&agent_role=analyst", "/admin/ai?tab=usage&days=7&agent_role=analyst"],
      ["/admin/ai-usage/models", "/admin/ai?tab=models"],
      ["/admin/ai-usage/queue", "/admin/ai?tab=queue"],
      ["/admin/ai-usage/quality?run_id=r9", "/admin/ai?tab=quality&run_id=r9"],
      ["/admin/data/sync", "/admin/data?tab=sync"],
      ["/admin/announcements?status=PUBLISHED", "/admin/content?tab=announcements&status=PUBLISHED"],
      ["/admin/kol?q=%E6%B8%B8%E8%B5%84", "/admin/content?tab=kol&q=%E6%B8%B8%E8%B5%84"],
      ["/admin/logs?category=auth&q=admin", "/admin/ops?tab=logs&category=auth&q=admin"],
    ];

    for (const [source, expectedTarget] of cases) {
      for (const host of ["127.0.0.1:3000", "localhost:3000"]) {
        const req = new NextRequest(`http://${host}${source}`, { headers: { host } });
        const res = middleware(req);
        expect(res.status, `${host}${source} must return 307`).toBe(307);
        const loc = res.headers.get("location");
        expect(loc, `${host}${source} location`).toBe(`http://${host}${expectedTarget}`);

        // Second hop must NOT redirect again (strict single-hop invariant)
        const hop2 = middleware(new NextRequest(loc!, { headers: { host } }));
        expect(hop2.headers.get("location"), `${source} must settle in 1 hop`).toBeNull();
      }
    }

    // All 10 retired admin paths must be registered in middleware matcher; /admin/data/universe must NOT
    const matcher = middlewareConfig.matcher;
    for (const path of [
      "/admin/activity",
      "/admin/membership",
      "/admin/ai-usage",
      "/admin/ai-usage/models",
      "/admin/ai-usage/queue",
      "/admin/ai-usage/quality",
      "/admin/data/sync",
      "/admin/announcements",
      "/admin/kol",
      "/admin/logs",
    ]) {
      expect(matcher, `matcher must include ${path}`).toContain(path);
    }
    expect(matcher).not.toContain("/admin/data/universe");

    const universeRes = middleware(
      new NextRequest("http://127.0.0.1:3000/admin/data/universe", { headers: { host: "127.0.0.1:3000" } })
    );
    expect(universeRes.headers.get("location")).toBeNull();
  });

  it("defends legacy /admin/* redirects against Host and X-Forwarded-Host injection", () => {
    for (const path of ["/admin/logs?category=auth", "/admin/ai-usage/models", "/admin/membership?tab=codes"]) {
      const req = new NextRequest(`http://127.0.0.1:3000${path}`, {
        headers: {
          host: "evil.com",
          "x-forwarded-host": "evil.com",
        },
      });
      const res = middleware(req);
      expect(res.status).toBe(307);
      const loc = res.headers.get("location") ?? "";
      expect(loc).toMatch(/^http:\/\/(?:127\.0\.0\.1|localhost):3000\/admin/);
      expect(loc).not.toContain("evil.com");
    }
  });

  it("consolidates /admin into strictly 7 pages, 7 top-level sidebar items, and clean internal links", () => {
    const pages = collectAdminPages(join(WEB_SRC, "app/admin"));
    expect(pages).toEqual([
      "/admin",
      "/admin/ai",
      "/admin/content",
      "/admin/data",
      "/admin/ops",
      "/admin/strategy",
      "/admin/users",
    ]);

    expect(ADMIN_NAV_ITEMS.map((item) => item.href)).toEqual([
      "/admin",
      "/admin/users",
      "/admin/ai",
      "/admin/data",
      "/admin/strategy",
      "/admin/content",
      "/admin/ops",
    ]);
    for (const item of ADMIN_NAV_ITEMS) {
      expect("pages" in item && Boolean((item as { pages?: unknown }).pages)).toBe(false);
    }
    expect(isAdminNavActive("/admin", "/admin")).toBe(true);
    expect(isAdminNavActive("/admin/ai", "/admin/ai")).toBe(true);
    expect(isAdminNavActive("/admin/content", "/admin/content")).toBe(true);
    expect(isAdminNavActive("/admin/ops", "/admin")).toBe(false);

    const sidebarHtml = renderToStaticMarkup(
      <AdminSidebar currentPath="/admin/ai" adminDisplayName="超级管理员" adminUsername="admin" />
    );
    expect(sidebarHtml).toContain('href="/admin/ai"');
    expect(sidebarHtml).toContain('href="/admin/content"');
    expect(sidebarHtml).not.toContain("/admin/ai-usage");
    expect(sidebarHtml).not.toContain("/admin/membership");
    expect(sidebarHtml).not.toContain("/admin/announcements");

    // Internal links across SettingsModal, QueueView, Evaluations, Evidence point directly to canonical routes
    const settingsSrc = readFileSync(join(WEB_SRC, "components/modals/SettingsModal.tsx"), "utf8");
    expect(settingsSrc).toContain('href="/admin/ai?tab=models"');
    expect(settingsSrc).not.toContain("/admin/ai-usage/models");
    const queueSrc = readFileSync(join(WEB_SRC, "components/admin/evaluations/QueueView.tsx"), "utf8");
    expect(queueSrc).toContain('href="/admin/ai?tab=usage"');
    const evalSrc = readFileSync(join(WEB_SRC, "components/admin/evaluations/Evaluations.tsx"), "utf8");
    expect(evalSrc).toContain('href="/admin/ai?tab=models"');
    const evidenceSrc = readFileSync(join(WEB_SRC, "components/admin/quality/Evidence.tsx"), "utf8");
    expect(evidenceSrc).toContain("/admin/data?tab=sync");
    expect(evidenceSrc).not.toContain("/admin/data/sync");
  });

  it("enforces strict AdminLayout RBAC: unauthenticated redirects to safe /login?next= preserving ?tab=, non-admin never mounts children", () => {
    const childSpy = vi.fn();
    function ProtectedProbe() {
      childSpy();
      return <div>SENSITIVE_ADMIN_DATA</div>;
    }

    // 1. Unauthenticated visitor on /admin/ai?tab=queue
    navMock.pathname = "/admin/ai";
    navMock.search = "tab=queue";
    let stateCall = 0;
    navMock.useStateOverride = (init) => {
      stateCall += 1;
      // First useState in AdminLayout is authReady: force true to verify post-hydration guard
      return stateCall === 1 ? [true, vi.fn()] : [typeof init === "function" ? (init as () => unknown)() : init, vi.fn()];
    };

    const guestHtml = renderToStaticMarkup(
      <AdminLayout>
        <ProtectedProbe />
      </AdminLayout>
    );
    expect(guestHtml).not.toContain("SENSITIVE_ADMIN_DATA");
    expect(childSpy).not.toHaveBeenCalled();
    for (const eff of navMock.effects) eff();
    expect(navMock.replace).toHaveBeenCalledWith("/login?next=%2Fadmin%2Fai%3Ftab%3Dqueue");

    // 2. Open redirect attempt on unauthenticated pathname
    navMock.replace.mockClear();
    navMock.effects = [];
    navMock.pathname = "//evil.com/phish";
    navMock.search = "tab=logs";
    stateCall = 0;
    renderToStaticMarkup(
      <AdminLayout>
        <ProtectedProbe />
      </AdminLayout>
    );
    for (const eff of navMock.effects) eff();
    expect(navMock.replace).toHaveBeenCalledWith("/login?next=%2F");

    // 3. Authenticated non-admin trader must be blocked, redirected to "/", and never mount children
    navMock.replace.mockClear();
    navMock.effects = [];
    navMock.pathname = "/admin/content";
    navMock.search = "tab=kol";
    useAuthStore.getState().setAuth(
      { user_id: "u2", username: "trader", display_name: "普通会员", role: "trader" },
      "trader-tok"
    );
    stateCall = 0;
    const traderHtml = renderToStaticMarkup(
      <AdminLayout>
        <ProtectedProbe />
      </AdminLayout>
    );
    expect(traderHtml).not.toContain("SENSITIVE_ADMIN_DATA");
    expect(childSpy).not.toHaveBeenCalled();
    for (const eff of navMock.effects) eff();
    expect(navMock.replace).toHaveBeenCalledWith("/");
    expect(useTerminalStore.getState().toasts.some((t) => t.title.includes("无权访问管理后台"))).toBe(true);
  });

  it("renders /about, /privacy and /terms focused on A-share SaaS with 6 workbenches, 4-act timeline & zero US options residue", () => {
    const aboutHtml = renderToStaticMarkup(<AboutLandingPage />);
    const privacyHtml = renderToStaticMarkup(<PrivacyPage />);
    const termsHtml = renderToStaticMarkup(<TermsPage />);
    const combined = `${aboutHtml}\n${privacyHtml}\n${termsHtml}`;

    // Zero US options / retired vendor / stale 15-strategy residue
    for (const forbidden of [
      "#us-options",
      "美股期权",
      "0DTE",
      "GEX",
      "Massive",
      "Finnhub",
      "FMP",
      "Polygon",
      "OPRA",
      "15 套",
      "内测服务条款",
    ]) {
      expect(combined, `must not contain ${forbidden}`).not.toContain(forbidden);
    }

    // All 6 real A-share workbenches + CTA links present on /about
    for (const href of ['href="/"', 'href="/theme"', 'href="/screener"', 'href="/agent"', 'href="/review"', 'href="/trade"', 'href="/register"', 'href="/login"', 'href="/terms"', 'href="/privacy"']) {
      expect(aboutHtml, `/about must link to ${href}`).toContain(href);
    }
    for (const label of ["实盘看盘", "市场全景", "选股策略", "AI 情报室", "盘后复盘", "计划与账本", "6 套", "08:45", "09:30", "选股与 AI", "15:00"]) {
      expect(aboutHtml, `/about must showcase ${label}`).toContain(label);
    }

    // Updated legal copy reflects A-share SaaS, AI disclaimer, and barrage governance
    expect(privacyHtml).toContain("A 股个人数据按账号严格隔离");
    expect(privacyHtml).toContain("AI 参谋与全站弹幕隐私边界");
    expect(termsHtml).toContain("非投资建议与 AI 参谋免责声明");
    expect(termsHtml).toContain("全站弹幕与理性交流规范");
  });
});
