import React, { isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AdminLayout from "@/app/admin/layout";
import { AiUsagePanel } from "@/components/admin/AiUsagePanel";
import { AuditLogsPanel } from "@/components/admin/AuditLogsPanel";
import { MembershipLedgerTab } from "@/components/admin/MembershipLedgerTab";
import { MembershipPlansTab } from "@/components/admin/MembershipPlansTab";
import { clearQueriesOnUserChange } from "@/components/providers/QueryProvider";
import { adminApi } from "@/lib/adminApi";
import { PGC_SESSION_HINT_KEY, useAuthStore } from "@/stores/useAuthStore";
import { useTerminalStore } from "@/stores/useTerminalStore";

const hookMock = vi.hoisted(() => ({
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
    const hit = hookMock.useStateOverride?.(init);
    return hit ?? actual.useState(init as never);
  }) as typeof actual.useState;
  return {
    ...actual,
    default: actual.default,
    useState: patchedUseState,
    useEffect: (fn: () => void | (() => void)) => {
      hookMock.effects.push(fn);
    },
  };
});

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: hookMock.replace, push: hookMock.push, prefetch: vi.fn() }),
  usePathname: () => hookMock.pathname,
  useSearchParams: () => new URLSearchParams(hookMock.search),
}));

function findButtonByText(
  node: ReactNode,
  text: string
): ReactElement<{ onClick?: () => unknown; children?: ReactNode }> | null {
  if (!node || typeof node !== "object") return null;
  if (Array.isArray(node)) {
    for (const child of node) {
      const hit = findButtonByText(child, text);
      if (hit) return hit;
    }
    return null;
  }
  if (!isValidElement<{ onClick?: () => unknown; children?: ReactNode }>(node)) return null;
  if (node.type === "button") {
    const rendered = renderToStaticMarkup(node);
    if (rendered.includes(text)) return node;
  }
  return findButtonByText(node.props.children, text);
}

function runAndCollectCleanups(): Array<() => void> {
  const cleanups: Array<() => void> = [];
  const batch = hookMock.effects.splice(0);
  for (const eff of batch) {
    const c = eff();
    if (typeof c === "function") cleanups.push(c);
  }
  return cleanups;
}

describe("Batch A4 R1 regression: P1-1..P1-5 behavior invariants", () => {
  beforeEach(() => {
    vi.stubGlobal("React", React);
    vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
    hookMock.pathname = "/admin";
    hookMock.search = "";
    hookMock.replace.mockClear();
    hookMock.push.mockClear();
    hookMock.effects = [];
    hookMock.useStateOverride = null;
    useTerminalStore.setState(useTerminalStore.getInitialState());
    useAuthStore.getState().clearAuth();
  });

  afterEach(() => {
    hookMock.useStateOverride = null;
    useAuthStore.getState().clearAuth();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("P1-1: AdminLayout still enforces RBAC redirects when hideIdentity=true", () => {
    const childSpy = vi.fn();
    function ProtectedProbe() {
      childSpy();
      return <div>ADMIN_ONLY_SECRET</div>;
    }

    // 1. Guest with hideIdentity=true on /admin/ai?tab=usage&days=30
    hookMock.pathname = "/admin/ai";
    hookMock.search = "tab=usage&days=30";
    useTerminalStore.setState({ hideIdentity: true });
    let stateIdx = 0;
    hookMock.useStateOverride = (init) => {
      stateIdx += 1;
      const val = typeof init === "function" ? (init as () => unknown)() : init;
      return [stateIdx === 1 ? true : val, vi.fn()];
    };

    const guestHtml = renderToStaticMarkup(
      <AdminLayout>
        <ProtectedProbe />
      </AdminLayout>
    );
    expect(guestHtml).not.toContain("ADMIN_ONLY_SECRET");
    expect(childSpy).not.toHaveBeenCalled();
    runAndCollectCleanups();
    expect(hookMock.replace).toHaveBeenCalledWith(
      "/login?next=%2Fadmin%2Fai%3Ftab%3Dusage%26days%3D30"
    );

    // 2. Non-admin trader with hideIdentity=true must still redirect to "/" with 0 child mounts
    hookMock.replace.mockClear();
    hookMock.effects = [];
    useAuthStore.getState().setAuth(
      { user_id: "trd-1", username: "trader", display_name: "普通会员", role: "trader" },
      "trader-tok"
    );
    useTerminalStore.setState({ hideIdentity: true });
    stateIdx = 0;
    const traderHtml = renderToStaticMarkup(
      <AdminLayout>
        <ProtectedProbe />
      </AdminLayout>
    );
    expect(traderHtml).not.toContain("ADMIN_ONLY_SECRET");
    expect(childSpy).not.toHaveBeenCalled();
    runAndCollectCleanups();
    expect(hookMock.replace).toHaveBeenCalledWith("/");

    // 3. Authenticated admin with hideIdentity=true sees privacy cover without redirecting
    hookMock.replace.mockClear();
    hookMock.effects = [];
    useAuthStore.getState().setAuth(
      { user_id: "adm-1", username: "admin", display_name: "管理员", role: "admin" },
      "admin-tok"
    );
    useTerminalStore.setState({ hideIdentity: true });
    stateIdx = 0;
    const adminHtml = renderToStaticMarkup(
      <AdminLayout>
        <ProtectedProbe />
      </AdminLayout>
    );
    expect(adminHtml).not.toContain("ADMIN_ONLY_SECRET");
    runAndCollectCleanups();
    expect(hookMock.replace).not.toHaveBeenCalled();
  });

  it("P1-2: cross-tab logout or role downgrade revokes admin state and clears TanStack Query cache", () => {
    const bag = new Map<string, string>();
    const storageEvents: Array<{ key: string | null; newValue: string | null }> = [];
    const mockWindow = new EventTarget();
    vi.stubGlobal("window", mockWindow);
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => bag.get(k) ?? null,
      setItem: (k: string, v: string) => {
        bag.set(k, v);
        storageEvents.push({ key: k, newValue: v });
      },
      removeItem: (k: string) => {
        bag.delete(k);
        storageEvents.push({ key: k, newValue: null });
      },
    });

    const emitStorage = (key: string | null, newValue: string | null) => {
      const ev = new Event("storage") as StorageEvent;
      Object.defineProperty(ev, "key", { value: key });
      Object.defineProperty(ev, "newValue", { value: newValue });
      mockWindow.dispatchEvent(ev);
    };

    const client = new QueryClient();
    const unsubscribe = clearQueriesOnUserChange(client);

    // Tab B is logged in as admin with cached admin query data
    const adminUser = { user_id: "adm-1", username: "admin", display_name: "管理员", role: "admin" };
    useAuthStore.getState().setAuth(adminUser, "admin-tok");
    client.setQueryData(["admin-overview"], { online_count: 18 });
    expect(client.getQueryCache().getAll()).toHaveLength(1);

    // Scenario A: Tab A logs out -> removes PGC_SESSION_HINT_KEY -> storage event reaches Tab B
    emitStorage(PGC_SESSION_HINT_KEY, null);
    expect(useAuthStore.getState().authUser).toBeNull();
    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(client.getQueryCache().getAll()).toHaveLength(0);

    // Scenario B: Tab B is admin again; Tab A switches to trader (captures actual localStorage mutations & replays as cross-tab events)
    useAuthStore.getState().setAuth(adminUser, "admin-tok");
    client.setQueryData(["admin-users"], { total: 2 });
    expect(client.getQueryCache().getAll()).toHaveLength(1);

    storageEvents.length = 0;
    const traderUser = { user_id: "trd-2", username: "trader", display_name: "普通会员", role: "trader" };
    // Simulate Tab A calling setAuth(traderUser, "trd-tok") on its own store and broadcasting storage writes to Tab B
    const savedTabB = { authUser: useAuthStore.getState().authUser, accessToken: useAuthStore.getState().accessToken };
    useAuthStore.getState().setAuth(traderUser, "trd-tok");
    const tabAWrites = [...storageEvents];
    // Restore Tab B pre-event in-memory state + admin cache, then deliver Tab A's storage events
    useAuthStore.setState({ authUser: savedTabB.authUser, accessToken: savedTabB.accessToken });
    client.setQueryData(["admin-users"], { total: 2 });
    for (const ev of tabAWrites) emitStorage(ev.key, ev.newValue);

    expect(useAuthStore.getState().authUser?.role).not.toBe("admin");
    expect(client.getQueryCache().getAll()).toHaveLength(0);

    // Scenario C: Same user_id downgraded from admin -> trader also clears QueryClient
    useAuthStore.getState().setAuth(adminUser, "admin-tok");
    client.setQueryData(["admin-ops"], { ok: true });
    useAuthStore.getState().setAuth({ ...adminUser, role: "trader" }, "downgraded-tok");
    expect(client.getQueryCache().getAll()).toHaveLength(0);

    unsubscribe();
    client.clear();
  });

  it("P1-3: MembershipLedgerTab, AiUsagePanel and AuditLogsPanel (including CSV export) consume deep-link query params", async () => {
    // 1. /admin/users?tab=ledger&user_id=u1
    hookMock.pathname = "/admin/users";
    hookMock.search = "tab=ledger&user_id=u1";
    const listLedgerSpy = vi.spyOn(adminApi, "listLedger").mockResolvedValue({
      items: [],
      ledger: [],
      total: 0,
      limit: 30,
      offset: 0,
    });
    renderToStaticMarkup(<MembershipLedgerTab />);
    runAndCollectCleanups();
    expect(listLedgerSpy).toHaveBeenCalledWith(expect.objectContaining({ user_id: "u1" }));

    // 2. /admin/ai?tab=usage&days=7
    hookMock.pathname = "/admin/ai";
    hookMock.search = "tab=usage&days=7";
    const getAiUsageSpy = vi.spyOn(adminApi, "getAiUsage").mockResolvedValue({} as never);
    vi.spyOn(adminApi, "getAiMeteringPolicy").mockResolvedValue({} as never);
    renderToStaticMarkup(<AiUsagePanel />);
    runAndCollectCleanups();
    expect(getAiUsageSpy).toHaveBeenCalledWith(expect.objectContaining({ days: 7 }));

    // 3. /admin/ops?tab=logs&q=admin&target_user_id=u1 (list + CSV export)
    hookMock.pathname = "/admin/ops";
    hookMock.search = "tab=logs&q=admin&target_user_id=u1";
    const listLogsSpy = vi.spyOn(adminApi, "listLogs").mockResolvedValue({
      items: [],
      logs: [],
      total: 0,
      limit: 40,
      offset: 0,
    });
    const exportCsvSpy = vi.spyOn(adminApi, "exportLogsCsv").mockResolvedValue({
      blob: new Blob(["csv"]),
      filename: "audit.csv",
    });

    let capturedTree: ReactNode = null;
    function AuditProbe() {
      capturedTree = AuditLogsPanel();
      return capturedTree as ReactElement;
    }
    renderToStaticMarkup(<AuditProbe />);
    runAndCollectCleanups();
    expect(listLogsSpy).toHaveBeenCalledWith(
      expect.objectContaining({ q: "admin", target_user_id: "u1" })
    );

    const exportBtn = findButtonByText(capturedTree, "导出 CSV");
    expect(exportBtn).not.toBeNull();
    await exportBtn!.props.onClick?.();
    expect(exportCsvSpy).toHaveBeenCalledWith(
      expect.objectContaining({ q: "admin", target_user_id: "u1", limit: 5000 })
    );
  });

  it("P1-4: AiUsagePanel cancels stale failure callback after unmount (tab switch) with 0 global toasts", async () => {
    hookMock.pathname = "/admin/ai";
    hookMock.search = "tab=usage";
    let rejectUsage!: (err: Error) => void;
    const usagePromise = new Promise<never>((_, reject) => {
      rejectUsage = reject;
    });
    vi.spyOn(adminApi, "getAiUsage").mockReturnValue(usagePromise);
    vi.spyOn(adminApi, "getAiMeteringPolicy").mockReturnValue(new Promise(() => {}));

    renderToStaticMarkup(<AiUsagePanel />);
    const cleanups = runAndCollectCleanups();
    // Simulate user immediately switching from usage tab to queue tab (unmount)
    for (const cleanup of cleanups) cleanup();

    rejectUsage(new Error("Simulated delayed failure after unmount"));
    await Promise.resolve();
    await Promise.resolve();
    await new Promise((r) => setTimeout(r, 0));

    expect(useTerminalStore.getState().toasts).toHaveLength(0);
  });

  it("P1-5: MembershipPlansTab hides US options copy while keeping legacy backend feature keys intact on save", async () => {
    const updatePlanSpy = vi.spyOn(adminApi, "updatePlan").mockImplementation(async (code, body) => ({
      plan_code: code,
      name: body.name ?? code,
      tier_rank: body.tier_rank ?? 3,
      description: body.description ?? "",
      enabled: body.enabled ?? true,
      quotas: body.quotas ?? {},
      features: body.features ?? {},
    }));

    const preloadedDraft = {
      plan_code: "vip",
      name: "旗舰版",
      tier_rank: 3,
      description: "高配算力与全套情报",
      enabled: true,
      quotas: { ai_calls_per_day: "1200" },
      features: {
        ashare_basic: true,
        public_review: true,
        advanced_screener: true,
        us_options_basic: false,
        us_options_full: true,
        priority_compute: true,
      },
    };

    let stateIdx = 0;
    hookMock.useStateOverride = (init) => {
      stateIdx += 1;
      const val = typeof init === "function" ? (init as () => unknown)() : init;
      // First useState in MembershipPlansTab is `drafts`
      if (stateIdx === 1) return [[preloadedDraft], vi.fn()];
      if (stateIdx === 2) return [false, vi.fn()];
      return [val, vi.fn()];
    };

    let capturedTree: ReactNode = null;
    function PlansProbe() {
      capturedTree = MembershipPlansTab();
      return capturedTree as ReactElement;
    }
    const html = renderToStaticMarkup(<PlansProbe />);
    expect(html).toContain("A股基础看盘");
    expect(html).toContain("公开复盘");
    expect(html).toContain("高阶选股");
    expect(html).toContain("优先算力");
    expect(html).not.toContain("美股期权基础");
    expect(html).not.toContain("美股全功能");
    expect(html).not.toContain("美股");

    const saveBtn = findButtonByText(capturedTree, "保存旗舰版配置");
    expect(saveBtn).not.toBeNull();
    await saveBtn!.props.onClick?.();
    expect(updatePlanSpy).toHaveBeenCalledWith(
      "vip",
      expect.objectContaining({
        features: expect.objectContaining({
          ashare_basic: true,
          us_options_basic: false,
          us_options_full: true,
          priority_compute: true,
        }),
      })
    );
  });
});
