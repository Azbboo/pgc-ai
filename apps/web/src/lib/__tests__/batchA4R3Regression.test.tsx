import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

(globalThis as unknown as { React: typeof React }).React = React;

const h = vi.hoisted(() => ({
  on: false,
  mounted: false,
  sc: 0,
  rc: 0,
  st: [] as unknown[],
  rf: [] as Array<{ current: unknown }>,
  ef: [] as Array<() => void | (() => void)>,
  cl: [] as Array<() => void>,
  lateSetters: 0,
  reset() {
    this.sc = 0; this.rc = 0; this.st = []; this.rf = [];
    this.ef = []; this.cl = []; this.lateSetters = 0; this.mounted = true;
  },
  begin() { this.sc = 0; this.rc = 0; this.ef = []; },
  flush() {
    for (const fn of this.ef.splice(0)) {
      const cleanup = fn();
      if (typeof cleanup === "function") this.cl.push(cleanup);
    }
  },
  unmount() {
    this.mounted = false;
    for (const fn of this.cl.splice(0)) fn();
  },
}));

const rq = vi.hoisted(() => ({
  data: new Map<string, unknown>(),
  refetch: vi.fn(async () => ({ isSuccess: true, data: undefined })),
  invalidate: vi.fn(async () => {}),
  cancel: vi.fn(async () => {}),
  setData: vi.fn(),
  reset() {
    this.data.clear(); this.refetch.mockClear();
    this.invalidate.mockClear(); this.cancel.mockClear(); this.setData.mockClear();
  },
}));

vi.mock("react", async () => {
  const actual = await vi.importActual<typeof import("react")>("react");
  return {
    ...actual,
    useState: <T,>(init: T | (() => T)) => {
      if (!h.on) return actual.useState(init);
      const i = h.sc++;
      if (!(i in h.st)) h.st[i] = typeof init === "function" ? (init as () => T)() : init;
      return [
        h.st[i] as T,
        (v: T | ((p: T) => T)) => {
          if (!h.mounted) h.lateSetters += 1;
          h.st[i] = typeof v === "function" ? (v as (p: T) => T)(h.st[i] as T) : v;
        },
      ] as const;
    },
    useRef: <T,>(init: T) => {
      if (!h.on) return actual.useRef(init);
      const i = h.rc++;
      if (!(i in h.rf)) h.rf[i] = { current: init };
      return h.rf[i] as { current: T };
    },
    useEffect: (fn: () => void | (() => void)) => (h.on ? void h.ef.push(fn) : actual.useEffect(fn)),
    useCallback: <T extends (...a: never[]) => unknown>(fn: T) => fn,
  };
});

vi.mock("zustand", async () => {
  const actual = await vi.importActual<typeof import("zustand")>("zustand");
  type Bound = ((sel?: (s: unknown) => unknown) => unknown) & { getState: () => unknown };
  const wrap = (store: Bound) =>
    Object.assign((sel?: (s: unknown) => unknown) => (h.on ? (sel ? sel(store.getState()) : store.getState()) : store(sel)), store);
  return {
    ...actual,
    create: (init?: unknown) =>
      init
        ? wrap(actual.create(init as never) as unknown as Bound)
        : (fn: unknown) => wrap(actual.create(fn as never) as unknown as Bound),
  };
});

vi.mock("@tanstack/react-query", async () => {
  const actual = await vi.importActual<typeof import("@tanstack/react-query")>("@tanstack/react-query");
  return {
    ...actual,
    useQueryClient: () => ({ invalidateQueries: rq.invalidate, cancelQueries: rq.cancel, setQueryData: rq.setData }),
    useQuery: (opts: { queryKey: unknown[] }) => {
      const k = JSON.stringify(opts.queryKey);
      let data: unknown;
      for (const [p, v] of rq.data.entries()) if (k.includes(p)) { data = v; break; }
      return { data, isLoading: false, isError: false, isFetching: false, refetch: rq.refetch };
    },
    useMutation: (o: {
      mutationFn: (a: unknown) => Promise<unknown>;
      onSuccess?: (r: unknown) => void;
      onError?: (e: Error) => void;
      onSettled?: () => unknown;
    }) => ({
      isPending: false,
      mutate: (a: unknown) => {
        let p: Promise<unknown>;
        try { p = Promise.resolve(o.mutationFn(a)); } catch (e) { p = Promise.reject(e); }
        void p.then(
          (r) => { o.onSuccess?.(r); return o.onSettled?.(); },
          (e) => { o.onError?.(e instanceof Error ? e : new Error(String(e))); return o.onSettled?.(); }
        );
      },
    }),
  };
});

const routerReplace = vi.fn();
let mockPath = "/admin/ops";
let mockParams = new URLSearchParams("");
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: routerReplace, push: vi.fn() }),
  usePathname: () => mockPath,
  useSearchParams: () => mockParams,
}));
vi.mock("next/link", () => ({
  default: ({ children, href, ...r }: { children?: React.ReactNode; href: string }) =>
    React.createElement("a", { href, ...r }, children),
}));
vi.mock("@/lib/adminLlmApi", async () => ({
  ...(await vi.importActual<typeof import("@/lib/adminLlmApi")>("@/lib/adminLlmApi")),
  updateLlmHub: vi.fn(),
}));

import AdminLayout from "@/app/admin/layout";
import { AboutLandingPage } from "@/components/about/AboutLandingPage";
import { AdminKolWorkspace } from "@/components/admin/AdminKolWorkspace";
import { AdminLlmHubCard } from "@/components/admin/AdminLlmHubCard";
import { AuditLogsPanel } from "@/components/admin/AuditLogsPanel";
import { BarrageSettings } from "@/components/admin/OpsBarrageCard";
import { OpsAlertForm } from "@/components/admin/OpsHealthAlertsCard";
import { TrialControl } from "@/components/admin/TrialControl";
import { useEvaluation } from "@/components/admin/evaluations/useEvaluation";
import { useInspections } from "@/components/admin/quality/useInspections";
import { clearQueriesOnUserChange } from "@/components/providers/QueryProvider";
import { adminApi } from "@/lib/adminApi";
import { updateLlmHub } from "@/lib/adminLlmApi";
import { barrageApi } from "@/lib/barrageApi";
import { ApiError } from "@/lib/httpClient";
import { kolApi } from "@/lib/kolApi";
import { PGC_AUTH_SYNC_KEY, PGC_SESSION_HINT_KEY, useAuthStore } from "@/stores/useAuthStore";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AuthUser } from "@/types/core";

type El = React.ReactElement<Record<string, unknown>>;
function walkEl(node: React.ReactNode, pred: (el: El) => boolean, descend = true): El | null {
  if (!node) return null;
  if (Array.isArray(node)) {
    for (const item of node) { const hit = walkEl(item, pred, descend); if (hit) return hit; }
    return null;
  }
  if (!React.isValidElement<Record<string, unknown>>(node)) return null;
  if (pred(node)) return node;
  if (descend && typeof node.type === "function") {
    try {
      const hit = walkEl((node.type as (p: Record<string, unknown>) => React.ReactNode)(node.props), pred, descend);
      if (hit) return hit;
    } catch { /* skip nested context-only components */ }
  }
  return walkEl(node.props.children as React.ReactNode, pred, descend);
}

function runInRender<T>(fn: () => T): T {
  let out!: T;
  const Probe = () => { h.begin(); out = fn(); return null; };
  renderToStaticMarkup(<Probe />);
  return out;
}

const flush = () => new Promise<void>((r) => setTimeout(r, 0));
const ADMIN: AuthUser = { user_id: "adm-1", username: "admin", display_name: "管理员", role: "admin" };

function createMemEnv() {
  const win = new EventTarget();
  const map = new Map<string, string>();
  const storage = {
    getItem: vi.fn((k: string) => map.get(k) ?? null),
    setItem: vi.fn((k: string, v: string) => void map.set(k, v)),
    removeItem: vi.fn((k: string) => void map.delete(k)),
  };
  vi.stubGlobal("window", win);
  vi.stubGlobal("localStorage", storage);
  const emit = (key: string | null, newValue: string | null) => {
    const ev = new Event("storage") as StorageEvent;
    Object.defineProperty(ev, "key", { value: key });
    Object.defineProperty(ev, "newValue", { value: newValue });
    win.dispatchEvent(ev);
  };
  return { map, storage, emit };
}

describe("Batch A4 R3 regressions (P1-2a/2b, P1-3, P1-4)", () => {
  beforeEach(() => {
    h.on = false; h.reset(); rq.reset(); routerReplace.mockReset();
    mockPath = "/admin/ops"; mockParams = new URLSearchParams("");
    useAuthStore.getState().clearAuth();
    useTerminalStore.setState({ hideIdentity: false, pushToast: vi.fn() });
  });

  afterEach(() => {
    h.on = false;
    useAuthStore.getState().clearAuth();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("P1-2a: /about initial hydration never resurrects admin or overwrites auth sync after cross-tab logout or downgrade", async () => {
    const { map, emit } = createMemEnv();
    const client = new QueryClient();
    const unsub = clearQueriesOnUserChange(client);

    // Sub-case A: Tab A logs out while /about refreshSession is in flight
    map.set(PGC_SESSION_HINT_KEY, "1");
    map.set(PGC_AUTH_SYNC_KEY, JSON.stringify({ uid: "adm-1", role: "admin", ts: 100 }));
    let resolveA!: (res: Response) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((r) => { resolveA = r; })));
    h.on = true; h.reset();
    runInRender(() => AboutLandingPage());
    h.flush();

    map.delete(PGC_SESSION_HINT_KEY); map.delete(PGC_AUTH_SYNC_KEY);
    emit(PGC_SESSION_HINT_KEY, null); emit(PGC_AUTH_SYNC_KEY, null);
    resolveA(Response.json({ access_token: "stale-a", user: ADMIN }));
    await flush();
    expect(useAuthStore.getState().authUser).toBeNull();
    expect(map.get(PGC_AUTH_SYNC_KEY)).toBeUndefined();

    // Sub-case B: Tab A switches to trader while /about refreshSession is in flight
    map.set(PGC_SESSION_HINT_KEY, "1");
    map.set(PGC_AUTH_SYNC_KEY, JSON.stringify({ uid: "adm-1", role: "admin", ts: 100 }));
    let resolveB!: (res: Response) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((r) => { resolveB = r; })));
    h.reset();
    runInRender(() => AboutLandingPage());
    h.flush();

    const traderMarker = JSON.stringify({ uid: "trd-2", role: "trader", ts: 200 });
    map.set(PGC_AUTH_SYNC_KEY, traderMarker);
    emit(PGC_AUTH_SYNC_KEY, traderMarker);
    resolveB(Response.json({ access_token: "stale-b", user: ADMIN }));
    await flush();
    expect(useAuthStore.getState().authUser).toBeNull();
    expect(JSON.parse(map.get(PGC_AUTH_SYNC_KEY) || "{}").role).toBe("trader");
    expect(map.get(PGC_SESSION_HINT_KEY)).toBe("1");

    // AdminLayout sharing the same store mounts 0 protected children
    h.on = false;
    const spy = vi.fn();
    const Secret = () => { spy(); return <div>SECRET_ADMIN</div>; };
    expect(renderToStaticMarkup(<AdminLayout><Secret /></AdminLayout>)).not.toContain("SECRET_ADMIN");
    expect(spy).not.toHaveBeenCalled();
    unsub(); client.clear();
  });

  it("P1-2b: same-admin refresh in Tab A skips redundant broadcast and never kicks hydrating Tab B /admin to /login", async () => {
    const { map, storage, emit } = createMemEnv();
    const client = new QueryClient();
    const unsub = clearQueriesOnUserChange(client);

    // 1. Same-admin setAuth must NOT rewrite PGC_AUTH_SYNC_KEY
    map.set(PGC_SESSION_HINT_KEY, "1");
    map.set(PGC_AUTH_SYNC_KEY, JSON.stringify({ uid: "adm-1", role: "admin", ts: 100 }));
    storage.setItem.mockClear();
    useAuthStore.getState().setAuth(ADMIN, "tok-a");
    expect(storage.setItem).not.toHaveBeenCalledWith(PGC_AUTH_SYNC_KEY, expect.any(String));

    // 2. Tab B hydrating /admin receives same-admin storage event mid-flight -> completes as admin with 0 redirects
    useAuthStore.setState({ authUser: null, accessToken: null, generation: 0 });
    let resolveAdmin!: (res: Response) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((r) => { resolveAdmin = r; })));
    mockPath = "/admin";
    const Secret = () => <div>ADMIN_OK</div>;
    h.on = true; h.reset();
    runInRender(() => AdminLayout({ children: React.createElement(Secret) }));
    h.flush();

    emit(PGC_AUTH_SYNC_KEY, JSON.stringify({ uid: "adm-1", role: "admin", ts: 999 }));
    resolveAdmin(Response.json({ access_token: "tok-b", user: ADMIN }));
    await flush();

    const tree = runInRender(() => AdminLayout({ children: React.createElement(Secret) }));
    h.flush();
    // If AdminLayout mistakenly rendered unauthorized redirect, executing it must catch any /login redirect
    const redirectEl = walkEl(tree, (el) => typeof el.type === "function" && (el.type as { name?: string }).name === "AdminUnauthorizedRedirect", false);
    if (redirectEl) {
      runInRender(() => (redirectEl.type as (p: Record<string, unknown>) => React.ReactNode)(redirectEl.props));
      h.flush();
    }
    expect(useAuthStore.getState().authUser?.role).toBe("admin");
    expect(routerReplace).not.toHaveBeenCalled();
    expect(walkEl(tree, (el) => el.type === Secret, false)).not.toBeNull();
    unsub(); client.clear();
  });

  it("P1-3: AuditLogsPanel visibly renders clearable actor_user_id=a1 and replaces it when actor changes to a2", async () => {
    const listSpy = vi.spyOn(adminApi, "listLogs").mockResolvedValue({ items: [], logs: [], total: 0, limit: 40, offset: 0 });
    const exportSpy = vi.spyOn(adminApi, "exportLogsCsv").mockResolvedValue({ blob: new Blob(["ok"]), filename: "audit.csv" });

    mockParams = new URLSearchParams("tab=logs&actor_user_id=a1");
    expect(renderToStaticMarkup(<AuditLogsPanel />)).toContain("a1");

    h.on = true; h.reset();
    const clearBtn = runInRender(() => walkEl(AuditLogsPanel(), (e) => e.type === "button" && e.props["aria-label"] === "清除操作人ID筛选"));
    h.flush();
    await flush();
    expect(clearBtn).not.toBeNull();
    expect(listSpy).toHaveBeenLastCalledWith(expect.objectContaining({ actor_user_id: "a1" }));

    // Typing a2 into actor input clears deep-linked actor_user_id for BOTH listLogs & exportLogsCsv
    const actorInput = runInRender(() => walkEl(AuditLogsPanel(), (e) => e.type === "input" && e.props.placeholder === "操作人用户名或标识"));
    (actorInput!.props.onChange as (e: { target: { value: string } }) => void)({ target: { value: "a2" } });
    const exportBtn = runInRender(() => walkEl(AuditLogsPanel(), (e) => e.type === "button" && String(e.props.children).includes("导出 CSV")));
    h.flush();
    await flush();
    expect(listSpy).toHaveBeenLastCalledWith(expect.objectContaining({ actor: "a2", actor_user_id: undefined }));
    await (exportBtn!.props.onClick as () => Promise<void>)();
    expect(exportSpy).toHaveBeenLastCalledWith(expect.objectContaining({ actor: "a2", actor_user_id: undefined }));

    // Clicking the clear button also clears actor_user_id
    h.reset();
    const clearBtn2 = runInRender(() => walkEl(AuditLogsPanel(), (e) => e.type === "button" && e.props["aria-label"] === "清除操作人ID筛选"));
    h.flush();
    await flush();
    (clearBtn2!.props.onClick as () => void)();
    runInRender(() => AuditLogsPanel());
    h.flush();
    await flush();
    expect(listSpy).toHaveBeenLastCalledWith(expect.objectContaining({ actor_user_id: undefined }));
  });

  it("P1-4: all 7 remaining admin mutation panels/hooks suppress post-unmount toasts, setters, and extra GETs", async () => {
    const pushToast = vi.fn();
    vi.stubGlobal("window", new EventTarget());
    useTerminalStore.setState({ pushToast });
    useAuthStore.getState().setAuth(ADMIN, "adm-tok");
    h.on = true;

    // 1. OpsAlertForm (OpsHealthAlertsCard)
    let rej1!: (e: Error) => void;
    vi.spyOn(adminApi, "updateOpsAlerts").mockImplementation(() => new Promise((_, r) => { rej1 = r; }));
    h.reset();
    const f1 = runInRender(() => walkEl(OpsAlertForm({
      config: { enabled: true, provider: "dingtalk", webhook_configured: true, webhook_preview: "https://***", cooldown_minutes: 30, disk_threshold_pct: 85, stale_threshold_minutes: 10 },
      onSaved: vi.fn(async () => {}), onTested: vi.fn(),
    }), (e) => e.type === "form"));
    h.flush();
    const p1 = (f1!.props.onSubmit as (e: { preventDefault: () => void }) => Promise<void>)({ preventDefault: () => {} });
    h.unmount(); rej1(new Error("fail")); await p1;
    expect(pushToast).not.toHaveBeenCalled(); expect(h.lateSetters).toBe(0);

    // 2. BarrageSettings (OpsBarrageCard)
    vi.spyOn(barrageApi, "getSettings").mockResolvedValue({ enabled: true, strategy_signals_enabled: true });
    vi.spyOn(barrageApi, "getMutes").mockResolvedValue([]);
    let rej2!: (e: Error) => void;
    vi.spyOn(barrageApi, "setSettings").mockImplementation(() => new Promise((_, r) => { rej2 = r; }));
    h.reset(); runInRender(() => BarrageSettings()); h.flush(); await flush();
    const sw = runInRender(() => walkEl(BarrageSettings(), (e) => e.type === "button" && e.props.role === "switch"));
    const p2 = (sw!.props.onClick as () => Promise<void>)();
    h.unmount(); rej2(new Error("fail")); await p2;
    expect(pushToast).not.toHaveBeenCalled(); expect(h.lateSetters).toBe(0);

    // 3. AdminLlmHubCard (409 conflict after unmount -> 0 toast, 0 setter, 0 refetch)
    rq.reset();
    rq.data.set("admin-llm-hub", {
      version: 1, llm_configured: true,
      profiles: [{ id: "p1", display_name: "主模型", protocol: "openai", model: "gpt-4o", base_url: "https://api.example.com", api_key_configured: true, enabled: true }],
      routes: {}, fallback_order: ["p1"],
    });
    let rej3!: (e: Error) => void;
    vi.mocked(updateLlmHub).mockImplementation(() => new Promise((_, r) => { rej3 = r; }));
    h.reset();
    const llmSw = runInRender(() => walkEl(AdminLlmHubCard(), (e) => e.type === "input" && e.props.role === "switch"));
    h.flush();
    (llmSw!.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: false } });
    const llmSave = runInRender(() => walkEl(AdminLlmHubCard(), (e) => e.type === "button" && String(e.props.children).includes("保存全部配置")));
    const p3 = (llmSave!.props.onClick as () => Promise<void>)();
    h.unmount(); rej3(new ApiError("conflict", 409)); await p3;
    expect(pushToast).not.toHaveBeenCalled(); expect(h.lateSetters).toBe(0); expect(rq.refetch).not.toHaveBeenCalled();

    // 4. TrialControl (reject after unmount -> 0 setter, 0 extra refetch)
    rq.reset();
    rq.data.set("registration-gift", { enabled: false, days: 7, available: true, plan_name: "专业版", revision: 1 });
    let rej4!: (e: Error) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((_, r) => { rej4 = r; })));
    h.reset();
    const tChk = runInRender(() => walkEl(TrialControl(), (e) => e.type === "input" && e.props.type === "checkbox"));
    h.flush();
    (tChk!.props.onChange as (e: { target: { checked: boolean } }) => void)({ target: { checked: true } });
    const tSave = runInRender(() => walkEl(TrialControl(), (e) => e.type === "button" && e.props.children === "保存赠送设置"));
    const p4 = (tSave!.props.onClick as () => Promise<void>)();
    h.unmount(); rej4(new Error("fail")); await p4;
    expect(h.lateSetters).toBe(0); expect(rq.refetch).not.toHaveBeenCalled();

    // 5. useInspections (resolve & reject after unmount -> 0 toast, 0 setter, 0 history refetch)
    for (const ok of [true, false]) {
      rq.reset();
      let res5!: (r: Response) => void; let rej5!: (e: Error) => void;
      vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((rs, rj) => { res5 = rs; rej5 = rj; })));
      h.reset();
      const insp = runInRender(() => useInspections());
      h.flush();
      insp.request.mutate({ kind: "capture" });
      h.unmount();
      if (ok) res5(Response.json({ run_id: "r1", checks: [] })); else rej5(new Error("fail"));
      await flush();
      expect(pushToast).not.toHaveBeenCalled(); expect(h.lateSetters).toBe(0); expect(rq.refetch).not.toHaveBeenCalled();
    }

    // 6. useEvaluation (resolve after unmount -> 0 toast, 0 setter, 0 invalidateQueries)
    rq.reset();
    let res6!: (r: Response) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((r) => { res6 = r; })));
    h.reset();
    const ev = runInRender(() => useEvaluation());
    h.flush();
    ev.act.mutate("run-1");
    h.unmount();
    res6(Response.json({ run_id: "run-1", state: "cancelled" }));
    await flush();
    expect(pushToast).not.toHaveBeenCalled(); expect(h.lateSetters).toBe(0); expect(rq.invalidate).not.toHaveBeenCalled();

    // 7. KolAdminPanel + AdminKolWorkspace (sync resolve after unmount -> 0 toast, 0 setter, 0 refetch/invalidate)
    rq.reset();
    rq.data.set("kol", { authors: [] });
    let res7!: (r: { ok: boolean }) => void;
    vi.spyOn(kolApi, "triggerSync").mockImplementation(() => new Promise((r) => { res7 = r; }));
    h.reset();
    const syncBtn = runInRender(() => walkEl(AdminKolWorkspace(), (e) => e.type === "button" && String(e.props.children).includes("立即同步点评")));
    h.flush();
    expect(syncBtn).not.toBeNull();
    const p7 = (syncBtn!.props.onClick as () => Promise<void>)();
    h.unmount(); res7({ ok: true }); await p7;
    expect(pushToast).not.toHaveBeenCalled(); expect(h.lateSetters).toBe(0);
    expect(rq.refetch).not.toHaveBeenCalled(); expect(rq.invalidate).not.toHaveBeenCalled();
  });
});
