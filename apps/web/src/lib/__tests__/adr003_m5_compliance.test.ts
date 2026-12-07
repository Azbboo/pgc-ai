import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type {
  ApiAccountMembershipResponse,
  ApiAccountProfileResponse,
  ApiAccountSessionsResponse,
  ApiActiveAnnouncementsResponse,
  ApiPublicAuthConfigResponse,
  ApiRegisterRequest,
} from "@pgc-ai/api-contract";
import { isAccountPath, isAdminPath } from "../routes";

const WEB_SRC = path.resolve(__dirname, "../..");

function readSrc(relPath: string): string {
  return fs.readFileSync(path.join(WEB_SRC, relPath), "utf-8");
}

function lineCount(relPath: string): number {
  return readSrc(relPath).split("\n").length;
}

describe("M5 ADR-003 compliance, contracts, routes & file limits", () => {
  it("recognizes /account and /admin route helpers and matches @pgc-ai/api-contract types", () => {
    expect(isAccountPath("/account")).toBe(true);
    expect(isAccountPath("/account/security")).toBe(true);
    expect(isAccountPath("/")).toBe(false);
    expect(isAdminPath("/admin")).toBe(true);
    expect(isAdminPath("/admin/users")).toBe(true);
    expect(isAdminPath("/account")).toBe(false);

    const cfg: ApiPublicAuthConfigResponse = {
      registration_mode: "invite_only",
      invite_required: true,
    };
    const reg: ApiRegisterRequest = {
      username: "trader_a",
      password: "secret_password",
      invite_code: "INV-123",
    };
    const profile: ApiAccountProfileResponse = {
      user_id: "u1",
      username: "trader_a",
      display_name: "测试员",
      role: "trader",
      status: "active",
      must_change_password: false,
      plan_code: "free",
    };
    const membership: ApiAccountMembershipResponse = {
      plan_code: "free",
      plan_name: "免费版",
      tier_rank: 1,
      status: "active",
      features: { ashare_basic: true },
      quotas: { max_monitor_rules: 5 },
      usage: { monitor_rules_used: 2 },
      overrides: [],
      ledger: [],
      recent_ledger: [],
    };
    const sessions: ApiAccountSessionsResponse = { items: [], sessions: [] };
    const announcements: ApiActiveAnnouncementsResponse = {
      items: [],
      announcements: [],
      unread_count: 0,
    };

    expect(cfg.invite_required).toBe(true);
    expect(reg.invite_code).toBe("INV-123");
    expect(profile.plan_code).toBe("free");
    expect(membership.tier_rank).toBe(1);
    expect(sessions.items).toEqual([]);
    expect(announcements.unread_count).toBe(0);
  });

  it("strips all ops/LLM markers from SettingsModal.tsx and keeps viewing prefs", () => {
    const src = readSrc("components/modals/SettingsModal.tsx");
    const removed = [
      "systemStatus",
      "syncDirectory",
      "triggerSync",
      "agentConfig",
      "updateAgentConfig",
      "UsAdminUniversePanel",
      "同步全市场 5000+ 股票",
      "刷新近 20 日行情",
      "保存 AI 模型配置",
      "meoz",
    ];
    for (const marker of removed) {
      expect(src).not.toContain(marker);
    }
    expect(src).toContain("看盘偏好设置");
    expect(src).toContain("红涨绿跌");
    expect(src).toContain("绿涨红跌");
  });

  it("enforces RBAC guards in TopWorkstationBar.tsx and StrategyEvolutionPanel.tsx", () => {
    const topbar = readSrc("components/layout/TopWorkstationBar.tsx");
    expect(topbar).toContain("看盘偏好设置");
    expect(topbar).not.toContain("行情源、配色与 AI 设置");
    expect(topbar).toContain('href="/account"');
    expect(topbar).toContain('href="/admin"');
    expect(topbar).toContain('role === "admin"');

    const evo = readSrc("components/screener/StrategyEvolutionPanel.tsx");
    expect(evo).toContain("useAuthStore");
    expect(evo).toContain('role === "admin"');
  });

  it("keeps all M5 modified/created files under 500 lines and free of prohibited jargon", () => {
    const m5Files = [
      "types/core.ts",
      "lib/routes.ts",
      "lib/httpClient.ts",
      "lib/accountApi.ts",
      "lib/api.ts",
      "hooks/intradaySocketHelpers.ts",
      "hooks/useIntradaySocket.ts",
      "hooks/useUsOptionsSocket.ts",
      "components/auth/AuthHeroShowcase.tsx",
      "components/auth/AuthFormFields.tsx",
      "components/auth/AuthSplitScreen.tsx",
      "components/modals/SettingsModal.tsx",
      "components/layout/AnnouncementBanner.tsx",
      "components/layout/TopWorkstationBar.tsx",
      "components/screener/StrategyEvolutionPanel.tsx",
      "components/screener/StrategyEvolutionLabSection.tsx",
      "components/screener/StrategyHistoryTable.tsx",
      "app/account/page.tsx",
      "components/account/AccountShell.tsx",
      "components/account/MembershipTab.tsx",
      "components/account/QuotaUsageTab.tsx",
      "components/account/SecurityDevicesTab.tsx",
      "components/account/NotificationsTab.tsx",
    ];

    for (const rel of m5Files) {
      expect(lineCount(rel), `${rel} should be < 500 lines`).toBeLessThan(500);
    }

    const userFacingUiFiles = [
      "app/account/page.tsx",
      "components/auth/AuthHeroShowcase.tsx",
      "components/auth/AuthFormFields.tsx",
      "components/auth/AuthSplitScreen.tsx",
      "components/modals/SettingsModal.tsx",
      "components/layout/AnnouncementBanner.tsx",
      "components/layout/TopWorkstationBar.tsx",
      "components/account/AccountShell.tsx",
      "components/account/MembershipTab.tsx",
      "components/account/QuotaUsageTab.tsx",
      "components/account/SecurityDevicesTab.tsx",
      "components/account/NotificationsTab.tsx",
      "components/screener/StrategyEvolutionPanel.tsx",
      "components/screener/StrategyEvolutionLabSection.tsx",
      "components/screener/StrategyHistoryTable.tsx",
      "components/workstation/RightCopilotPane.tsx",
    ];
    const forbidden = [
      /\bDuckDB\b/i,
      /\bRedis\b/i,
      /\bJWT\b/i,
      /\bAPI\b/i,
      /\bJSON\b/i,
      /\bWebSocket\b/i,
      /\bPolygon\b/i,
      /\bMassive\b/i,
      /\bOPRA\b/i,
      /工程/,
      /\bVWAP\b/i,
      /\bVBP\b/i,
      /\bSOP\b/i,
      /\bRolling 20D\b/i,
      /\bLIVE\b/,
      /\bIGNITE\b/,
      /\bBLEED\b/,
      /\bLAGGARD\b/,
      /\bStage 3\b/i,
      /\bSLOT\b/,
      /\bD3\b/,
      /\bTreemap\b/i,
      /\bMeoZ\b/i,
    ];

    for (const rel of userFacingUiFiles) {
      const raw = readSrc(rel);
      const withoutImports = raw
        .replace(/^import\s+[\s\S]*?from\s+["'][^"']+["'];?$/gm, "")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|\s)\/\/.*$/gm, "");
      const jsxTextMatches = Array.from(withoutImports.matchAll(/>([^<>{}\n]+)</g)).map((m) => m[1]);
      const stringLiteralMatches = Array.from(
        withoutImports.matchAll(/["'`]([^"'`\n]*(?:[\u4e00-\u9fff]| )[^"'`\n]*)["'`]/g)
      ).map((m) => m[1]);
      const userText = [...jsxTextMatches, ...stringLiteralMatches].join("\n");

      for (const re of forbidden) {
        expect(re.test(userText), `${rel} matched forbidden term ${re}`).toBe(false);
      }
      expect(/\b(?:window\.)?(?:alert|confirm|prompt)\s*\(/.test(withoutImports)).toBe(false);
    }
  });

  it("guards AccountShell.tsx useEffect against logout-triggered /auth/refresh and stale force_pwd", () => {
    const accountShellSrc = readSrc("components/account/AccountShell.tsx");
    expect(accountShellSrc).toContain("loggingOutRef");
    expect(accountShellSrc).toContain("hasHydratedRef");
    expect(accountShellSrc).toContain("await api.logout()");
    expect(accountShellSrc).toContain("if (loggingOutRef.current)");
    expect(accountShellSrc).toContain("Boolean(authUser.must_change_password)");
    expect(accountShellSrc).not.toContain("forcePwdParam");
  });
});
