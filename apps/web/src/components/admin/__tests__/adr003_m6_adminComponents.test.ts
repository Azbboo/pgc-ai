import fs from "node:fs";
import path from "node:path";
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ADMIN_NAV_ITEMS, AdminSidebar, isAdminNavActive } from "@/components/admin/AdminSidebar";
import { AiUsagePanel } from "@/components/admin/AiUsagePanel";
import { AnnouncementsPanel } from "@/components/admin/AnnouncementsPanel";
import { AuditLogsPanel } from "@/components/admin/AuditLogsPanel";
import { MembershipPanel } from "@/components/admin/MembershipPanel";
import { OpsConfigAndSyncCard } from "@/components/admin/OpsConfigAndSyncCard";
import { OpsPanel } from "@/components/admin/OpsPanel";
import { OverviewPanel } from "@/components/admin/OverviewPanel";
import { UsersPanel } from "@/components/admin/UsersPanel";

(globalThis as { React?: typeof React }).React = React;

function renderPanel(child: React.ReactElement) {
  return renderToStaticMarkup(React.createElement(QueryClientProvider, { client: new QueryClient() }, child));
}

const FORBIDDEN_UI_TERMS = [
  "DuckDB",
  "Redis",
  "JWT",
  "API",
  "JSON",
  "WebSocket",
  "Polygon",
  "Massive",
  "OPRA",
  "MeoZ",
  "工程",
];

function assertCleanRenderedHtml(html: string, label: string) {
  expect(html.length, `${label} rendered empty`).toBeGreaterThan(20);
  for (const sentinel of ["NaN", "undefined", "Infinity", "[object Object]"]) {
    expect(html, `${label} leaked sentinel ${sentinel}`).not.toContain(sentinel);
  }
  const textOnly = html.replace(/<[^>]+>/g, " ");
  for (const term of FORBIDDEN_UI_TERMS) {
    expect(textOnly.toLowerCase(), `${label} leaked forbidden term ${term}`).not.toContain(
      term.toLowerCase()
    );
  }
}

function collectTsxFiles(dir: string): string[] {
  if (!fs.existsSync(dir)) return [];
  const results: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === "__tests__") continue;
      results.push(...collectTsxFiles(full));
    } else if (entry.name.endsWith(".tsx") || entry.name.endsWith(".ts")) {
      results.push(full);
    }
  }
  return results;
}

describe("M6 admin components SSR & compliance", () => {
  it("renders AdminSidebar with all 8 management centers and active state matching", () => {
    expect(ADMIN_NAV_ITEMS).toHaveLength(8);
    expect(isAdminNavActive("/admin/logs", "/admin/ops")).toBe(true);
    expect(isAdminNavActive("/admin/data/sync", "/admin/data")).toBe(true);
    expect(ADMIN_NAV_ITEMS[6]).toMatchObject({
      label: "内容管理", subtitle: "公告与选手维护",
      pages: [
        { href: "/admin/announcements", label: "公告与通知" },
        { href: "/admin/kol", label: "选手维护" },
      ],
    });
    expect(ADMIN_NAV_ITEMS.filter((item) => isAdminNavActive("/admin/kol", item.href))).toEqual([ADMIN_NAV_ITEMS[6]]);
    for (const route of ["kol", "data", "data/sync"]) {
      const page = path.resolve(__dirname, "../../..", "app/admin", route, "page.tsx");
      expect(fs.existsSync(page), route).toBe(true);
    }
    expect(fs.existsSync(path.resolve(__dirname, "../../..", "app/admin/data/universe/page.tsx"))).toBe(false);
    expect(isAdminNavActive("/admin", "/admin")).toBe(true);
    expect(isAdminNavActive("/admin/users", "/admin")).toBe(false);
    expect(isAdminNavActive("/admin/users", "/admin/users")).toBe(true);

    const html = renderToStaticMarkup(
      React.createElement(AdminSidebar, {
        currentPath: "/admin/users",
        adminDisplayName: "管理员一号",
        adminUsername: "admin",
      })
    );
    assertCleanRenderedHtml(html, "AdminSidebar");
    for (const item of ADMIN_NAV_ITEMS) {
      expect(html).toContain(item.label);
      expect(html).toContain(item.href);
    }
  });

  it("renders legacy admin module panels cleanly in SSR without sentinel tokens or forbidden terms", () => {
    const panels = [
      ["OverviewPanel", OverviewPanel],
      ["UsersPanel", UsersPanel],
      ["MembershipPanel", MembershipPanel],
      ["AuditLogsPanel", AuditLogsPanel],
      ["AiUsagePanel", AiUsagePanel],
      ["AnnouncementsPanel", AnnouncementsPanel],
      ["OpsPanel", OpsPanel],
    ] as const;

    for (const [name, Component] of panels) {
      const html = renderPanel(React.createElement(Component));
      assertCleanRenderedHtml(html, name);
    }
  });

  it("enforces < 500 lines, zero native dialogs, and zero trading WS hooks across all M6 files", () => {
    const webSrc = path.resolve(__dirname, "../../..");
    const files = [
      path.join(webSrc, "lib/adminApi.ts"),
      ...collectTsxFiles(path.join(webSrc, "app/admin")),
      ...collectTsxFiles(path.join(webSrc, "components/admin")),
    ];
    const dialogRegex = /\b(?:window\.)?(?:alert|confirm|prompt)\s*\(/;

    expect(files.length).toBeGreaterThanOrEqual(20);
    for (const f of files) {
      const content = fs.readFileSync(f, "utf-8");
      const lines = content.split(/\r?\n/).length;
      expect(lines, `${path.relative(webSrc, f)} exceeds 500 lines (${lines})`).toBeLessThan(500);
      expect(dialogRegex.test(content), `${path.relative(webSrc, f)} contains native dialog`).toBe(
        false
      );
      expect(content).not.toContain("useIntradaySocket");
      expect(content).not.toContain("useUsOptionsSocket");
    }
  });

  it("renders OpsConfigAndSyncCard with neutral placeholder (zero API jargon in attributes)", () => {
    const html = renderPanel(
      React.createElement(OpsConfigAndSyncCard, {
        section: "model",
        overview: null,
        loading: false,
        onRefresh: async () => {},
      })
    );
    assertCleanRenderedHtml(html, "OpsConfigAndSyncCard");
    expect(html.toLowerCase()).not.toContain("api.deepseek");
    expect(html).toContain("https://llm.example.com/v1");
  });

  it("includes all backend plan feature keys in UserQuotaOverridesDialog and resets actionMode in UserDetailDrawer", () => {
    const webSrc = path.resolve(__dirname, "../../..");
    const overridesSource = fs.readFileSync(
      path.join(webSrc, "components/admin/UserQuotaOverridesDialog.tsx"),
      "utf-8"
    );
    for (const key of [
      "ai_calls_per_hour",
      "ai_calls_per_day",
      "max_monitor_rules",
      "max_watchlist",
      "research_pool_monthly",
      "clips_monthly",
      "ashare_basic",
      "public_review",
      "advanced_screener",
      "us_options_basic",
      "us_options_full",
      "priority_compute",
    ]) {
      expect(overridesSource).toContain(`"${key}"`);
    }

    const drawerSource = fs.readFileSync(
      path.join(webSrc, "components/admin/UserDetailDrawer.tsx"),
      "utf-8"
    );
    expect(drawerSource).toMatch(/useEffect\(\(\)\s*=>\s*\{\s*setActionMode\(null\);\s*\},\s*\[userId\]\)/);
  });
});
