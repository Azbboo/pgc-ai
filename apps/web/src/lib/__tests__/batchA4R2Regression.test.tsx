import React, { isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AdminLayout from "@/app/admin/layout";
import { AiMeteringPolicyCard } from "@/components/admin/AiMeteringPolicyCard";
import { AiUsagePanel } from "@/components/admin/AiUsagePanel";
import { AuditLogsPanel } from "@/components/admin/AuditLogsPanel";
import { MembershipPlansTab } from "@/components/admin/MembershipPlansTab";
import { clearQueriesOnUserChange } from "@/components/providers/QueryProvider";
import { adminApi } from "@/lib/adminApi";
import { silentRefreshAccessToken } from "@/lib/httpClient";
import { PGC_AUTH_SYNC_KEY, PGC_SESSION_HINT_KEY, useAuthStore } from "@/stores/useAuthStore";
import { useTerminalStore } from "@/stores/useTerminalStore";

const harness = vi.hoisted(() => ({
  pathname: "/admin",
  search: "",
  replace: vi.fn(),
  push: vi.fn(),
  stateSlots: [] as unknown[],
  refSlots: [] as Array<{ current: unknown }>,
  stateCursor: 0,
  refCursor: 0,
  postUnmountSetCalls: 0,
  unmounted: false,
  effects: [] as Array<() => void | (() => void)>,
  cleanups: [] as Array<() => void>,
  stateful: false,
}));

vi.mock("react", async () => {
  const actual = await vi.importActual<typeof import("react") & { default: typeof import("react") }>("react");
  const useStatePatched = ((init: unknown) => {
    if (!harness.stateful) return actual.useState(init as never);
    const idx = harness.stateCursor++;
    if (!(idx in harness.stateSlots)) {
      harness.stateSlots[idx] = typeof init === "function" ? (init as () => unknown)() : init;
    }
    const setter = (next: unknown) => {
      if (harness.unmounted) harness.postUnmountSetCalls += 1;
      harness.stateSlots[idx] =
        typeof next === "function" ? (next as (prev: unknown) => unknown)(harness.stateSlots[idx]) : next;
    };
    return [harness.stateSlots[idx], setter];
  }) as typeof actual.useState;
  const useRefPatched = ((init: unknown) => {
    if (!harness.stateful) return actual.useRef(init as never);
    const idx = harness.refCursor++;
    if (!(idx in harness.refSlots)) harness.refSlots[idx] = { current: init };
    return harness.refSlots[idx];
  }) as typeof actual.useRef;
  return {
    ...actual,
    default: actual.default,
    useState: useStatePatched,
    useRef: useRefPatched,
    useEffect: (fn: () => void | (() => void)) => {
      harness.effects.push(fn);
    },
  };
});

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: harness.replace, push: harness.push, prefetch: vi.fn() }),
  usePathname: () => harness.pathname,
  useSearchParams: () => new URLSearchParams(harness.search),
}));

function resetStatefulHarness() {
  harness.stateful = true;
  harness.stateSlots = [];
  harness.refSlots = [];
  harness.stateCursor = 0;
  harness.refCursor = 0;
  harness.postUnmountSetCalls = 0;
  harness.unmounted = false;
  harness.effects = [];
  harness.cleanups = [];
}

function renderPass(renderFn: () => ReactElement): ReactElement {
  harness.stateCursor = 0;
  harness.refCursor = 0;
  let captured!: ReactElement;
  function Probe() {
    captured = renderFn();
    return captured;
  }
  renderToStaticMarkup(<Probe />);
  return captured;
}

function flushEffects() {
  const pending = harness.effects.splice(0);
  for (const eff of pending) {
    const cleanup = eff();
    if (typeof cleanup === "function") harness.cleanups.push(cleanup);
  }
}

function unmountHarness() {
  harness.unmounted = true;
  for (const fn of harness.cleanups.splice(0)) fn();
}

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
  if (node.type === "button" && renderToStaticMarkup(node).includes(text)) return node;
  return findButtonByText(node.props.children, text);
}

describe("Batch A4 R2 regression: P1-2 hydration race, P1-3 full AuditLogs reset & P1-4 save-unmount guards", () => {
  beforeEach(() => {
    vi.stubGlobal("React", React);
    vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
    harness.pathname = "/admin";
    harness.search = "";
    harness.replace.mockClear();
    harness.push.mockClear();
    harness.stateful = false;
    harness.effects = [];
    harness.cleanups = [];
    useTerminalStore.setState(useTerminalStore.getInitialState());
    useAuthStore.setState({ authUser: null, accessToken: null, generation: 0 });
  });

  afterEach(() => {
    harness.stateful = false;
    useAuthStore.getState().clearAuth();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("P1-2: cross-tab logout or downgrade during Tab B initial hydration invalidates stale in-flight admin refresh", async () => {
    const mockWindow = new EventTarget();
    vi.stubGlobal("window", mockWindow);
    vi.stubGlobal("localStorage", { getItem: () => null, setItem: () => {}, removeItem: () => {} });

    const emitStorage = (key: string | null, newValue: string | null) => {
      const ev = new Event("storage") as StorageEvent;
      Object.defineProperty(ev, "key", { value: key });
      Object.defineProperty(ev, "newValue", { value: newValue });
      mockWindow.dispatchEvent(ev);
    };

    const client = new QueryClient();
    const unsubscribe = clearQueriesOnUserChange(client);
    const adminResponse = () =>
      Response.json({
        access_token: "stale-admin-tok",
        user: { user_id: "adm-1", username: "admin", display_name: "管理员", role: "admin" },
      });

    // Sub-case A: Tab A logs out while Tab B initial refresh (generation=0) is still in flight
    client.setQueryData(["admin-probe"], { ok: true });
    let resolveLogoutRace!: (res: Response) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((r) => { resolveLogoutRace = r; })));
    const pendingRefreshA = silentRefreshAccessToken();
    emitStorage(PGC_SESSION_HINT_KEY, null);
    resolveLogoutRace(adminResponse());
    const tokenA = await pendingRefreshA;
    expect(tokenA).toBeNull();
    expect(useAuthStore.getState().authUser).toBeNull();
    expect(client.getQueryCache().getAll()).toHaveLength(0);

    // Sub-case B: Tab A downgrades/switches to trader while Tab B initial refresh is in flight
    client.setQueryData(["admin-probe-2"], { ok: true });
    let resolveDowngradeRace!: (res: Response) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((r) => { resolveDowngradeRace = r; })));
    const pendingRefreshB = silentRefreshAccessToken();
    emitStorage(PGC_AUTH_SYNC_KEY, JSON.stringify({ uid: "trd-2", role: "trader", ts: Date.now() }));
    resolveDowngradeRace(adminResponse());
    const tokenB = await pendingRefreshB;
    expect(tokenB).toBeNull();
    expect(useAuthStore.getState().authUser).toBeNull();
    expect(client.getQueryCache().getAll()).toHaveLength(0);

    // Confirm AdminLayout mounts 0 protected children after invalidated hydration
    const childSpy = vi.fn();
    renderToStaticMarkup(
      <AdminLayout>
        {(() => {
          childSpy();
          return <div>SECRET</div>;
        })()}
      </AdminLayout>
    );
    expect(childSpy).toHaveBeenCalledTimes(1); // JSX evaluated before passing; verify rendered HTML excludes SECRET
    const Probe = () => {
      childSpy();
      return <div>SECRET</div>;
    };
    childSpy.mockClear();
    const html = renderToStaticMarkup(
      <AdminLayout>
        <Probe />
      </AdminLayout>
    );
    expect(html).not.toContain("SECRET");
    expect(childSpy).not.toHaveBeenCalled();

    unsubscribe();
    client.clear();
  });

  it("P1-3: AuditLogsPanel passes actor_user_id/start_at/end_at to list & export and clears target_user_id on same-page URL change", async () => {
    const listLogsSpy = vi.spyOn(adminApi, "listLogs").mockResolvedValue({
      items: [], logs: [], total: 0, limit: 40, offset: 0,
    });
    const exportCsvSpy = vi.spyOn(adminApi, "exportLogsCsv").mockResolvedValue({
      blob: new Blob(["csv"]), filename: "audit.csv",
    });

    // 1. Full deep-link with actor_user_id + start_at + end_at
    resetStatefulHarness();
    harness.pathname = "/admin/ops";
    harness.search = "tab=logs&actor_user_id=a1&start_at=2026-12-01&end_at=2026-12-27";
    const tree1 = renderPass(() => AuditLogsPanel());
    flushEffects();
    expect(listLogsSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({
        actor_user_id: "a1",
        start_at: "2026-12-01",
        end_at: "2026-12-27",
      })
    );
    await findButtonByText(tree1, "导出 CSV")!.props.onClick?.();
    expect(exportCsvSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({
        actor_user_id: "a1",
        start_at: "2026-12-01",
        end_at: "2026-12-27",
        limit: 5000,
      })
    );

    // 2. Same-page URL transition: ?tab=logs&q=admin&target_user_id=u1 -> ?tab=logs&q=ops must clear target_user_id
    resetStatefulHarness();
    listLogsSpy.mockClear();
    exportCsvSpy.mockClear();
    harness.search = "tab=logs&q=admin&target_user_id=u1";
    renderPass(() => AuditLogsPanel());
    flushEffects();
    expect(listLogsSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({ q: "admin", target_user_id: "u1" })
    );

    harness.search = "tab=logs&q=ops";
    renderPass(() => AuditLogsPanel());
    flushEffects();
    const treeAfterReset = renderPass(() => AuditLogsPanel());
    flushEffects();
    const lastListArg = listLogsSpy.mock.calls.at(-1)?.[0];
    expect(lastListArg).toMatchObject({ q: "ops" });
    expect(lastListArg?.target_user_id).toBeUndefined();

    await findButtonByText(treeAfterReset, "导出 CSV")!.props.onClick?.();
    const lastExportArg = exportCsvSpy.mock.calls.at(-1)?.[0];
    expect(lastExportArg).toMatchObject({ q: "ops", limit: 5000 });
    expect(lastExportArg?.target_user_id).toBeUndefined();
  });

  it("P1-4: save mutations on AiMeteringPolicyCard, MembershipPlansTab, and AiUsagePanel stay silent (0 toast, 0 setter, 0 extra GET) after unmount", async () => {
    const samplePolicy = {
      daily_budget_cny: 50,
      soft_warn_ratio: 0.8,
      credit_weights: { analyst: 1 },
      budget_status: { date: "2026-12-27", spent_cny: 10, daily_budget_cny: 50, usage_ratio: 0.2, state: "NORMAL" },
    };

    // Scenario 1: AiMeteringPolicyCard save -> unmount -> reject => 0 toasts, 0 post-unmount setters
    resetStatefulHarness();
    let rejectPolicy1!: (e: Error) => void;
    vi.spyOn(adminApi, "updateAiMeteringPolicy").mockImplementationOnce(
      () => new Promise((_, rej) => { rejectPolicy1 = rej; })
    );
    const onSaved1 = vi.fn();
    const cardTree = renderPass(() =>
      AiMeteringPolicyCard({ policy: samplePolicy as never, onSaved: onSaved1 })!
    );
    flushEffects();
    const saveTask1 = findButtonByText(cardTree, "保存热更新")!.props.onClick?.();
    unmountHarness();
    rejectPolicy1(new Error("policy fail"));
    await saveTask1;
    expect(useTerminalStore.getState().toasts).toHaveLength(0);
    expect(harness.postUnmountSetCalls).toBe(0);
    expect(onSaved1).not.toHaveBeenCalled();

    // Scenario 2: MembershipPlansTab save -> unmount -> reject => 0 toasts, 0 post-unmount setters
    resetStatefulHarness();
    vi.spyOn(adminApi, "listPlans").mockResolvedValue({ items: [], plans: [] });
    let rejectPlan!: (e: Error) => void;
    vi.spyOn(adminApi, "updatePlan").mockImplementationOnce(
      () => new Promise((_, rej) => { rejectPlan = rej; })
    );
    harness.stateSlots[0] = [{
      plan_code: "vip", name: "旗舰版", tier_rank: 3, description: "旗舰", enabled: true,
      quotas: { ai_calls_per_day: "1200" }, features: { ashare_basic: true },
    }];
    harness.stateSlots[1] = false;
    const plansTree = renderPass(() => MembershipPlansTab());
    flushEffects();
    const savePlanTask = findButtonByText(plansTree, "保存旗舰版配置")!.props.onClick?.();
    unmountHarness();
    rejectPlan(new Error("plan fail"));
    await savePlanTask;
    expect(useTerminalStore.getState().toasts).toHaveLength(0);
    expect(harness.postUnmountSetCalls).toBe(0);

    // Scenario 3 & 4: AiUsagePanel -> AiMeteringPolicyCard save -> unmount -> reject & resolve (0 toast, 0 setter, 0 extra GET)
    for (const outcome of ["reject", "resolve"] as const) {
      resetStatefulHarness();
      useTerminalStore.setState({ toasts: [] });
      const getUsageSpy = vi.spyOn(adminApi, "getAiUsage").mockResolvedValue({} as never);
      const getPolicySpy = vi.spyOn(adminApi, "getAiMeteringPolicy").mockResolvedValue(samplePolicy as never);
      let settleSave!: (val: unknown) => void;
      let rejectSave!: (err: Error) => void;
      vi.spyOn(adminApi, "updateAiMeteringPolicy").mockImplementationOnce(
        () => new Promise((res, rej) => { settleSave = (val) => res(val as never); rejectSave = rej; })
      );

      // Preload policy state in AiUsagePanel (state index 3: days, agentRole, data, policy, loading)
      harness.stateSlots[3] = samplePolicy;
      harness.stateSlots[4] = false;
      const usageTree = renderPass(() => AiUsagePanel());
      flushEffects();
      const usageCallsBefore = getUsageSpy.mock.calls.length;
      const policyCallsBefore = getPolicySpy.mock.calls.length;

      // Locate embedded AiMeteringPolicyCard element and render it under the same harness to trigger save
      const findPolicyEl = (node: ReactNode): ReactElement<{ policy: unknown; onSaved: (n: unknown) => void }> | null => {
        if (!node || typeof node !== "object") return null;
        if (Array.isArray(node)) {
          for (const c of node) {
            const hit = findPolicyEl(c);
            if (hit) return hit;
          }
          return null;
        }
        if (!isValidElement<{ children?: ReactNode }>(node)) return null;
        if (node.type === AiMeteringPolicyCard) return node as never;
        return findPolicyEl(node.props.children);
      };
      const policyEl = findPolicyEl(usageTree);
      expect(policyEl).not.toBeNull();
      const childStateStart = harness.stateCursor;
      const childRefStart = harness.refCursor;
      let childSaveTree!: ReactElement;
      function ChildProbe() {
        harness.stateCursor = childStateStart;
        harness.refCursor = childRefStart;
        childSaveTree = AiMeteringPolicyCard(policyEl!.props as never)!;
        return childSaveTree;
      }
      renderToStaticMarkup(<ChildProbe />);
      flushEffects();

      const saveTask = findButtonByText(childSaveTree, "保存热更新")!.props.onClick?.();
      unmountHarness();
      if (outcome === "reject") rejectSave(new Error("usage save fail"));
      else settleSave(samplePolicy);
      await saveTask;

      expect(useTerminalStore.getState().toasts).toHaveLength(0);
      expect(harness.postUnmountSetCalls).toBe(0);
      expect(getUsageSpy.mock.calls.length).toBe(usageCallsBefore);
      expect(getPolicySpy.mock.calls.length).toBe(policyCallsBefore);
    }
  });
});
