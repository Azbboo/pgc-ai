import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

(globalThis as { React?: typeof React }).React = React;

const memoryStorage = new Map<string, string>();
if (typeof globalThis.localStorage === "undefined") {
  Object.defineProperty(globalThis, "localStorage", {
    value: {
      getItem: (k: string) => memoryStorage.get(k) ?? null,
      setItem: (k: string, v: string) => {
        memoryStorage.set(k, v);
      },
      removeItem: (k: string) => {
        memoryStorage.delete(k);
      },
      clear: () => {
        memoryStorage.clear();
      },
    },
    configurable: true,
  });
}

if (typeof globalThis.document === "undefined") {
  const attrs = new Map<string, string>();
  Object.defineProperty(globalThis, "document", {
    value: {
      documentElement: {
        removeAttribute: (k: string) => attrs.delete(k),
        setAttribute: (k: string, v: string) => attrs.set(k, v),
        getAttribute: (k: string) => attrs.get(k) ?? null,
      },
    },
    configurable: true,
  });
}

const hookState = {
  cursor: 0,
  states: [] as unknown[],
  refs: [] as Array<{ current: unknown }>,
  effects: [] as Array<{ fn: () => void | (() => void); deps: unknown[] | undefined; cleanup?: void | (() => void) }>,
};

function resetHooks() {
  hookState.cursor = 0;
  hookState.states = [];
  hookState.refs = [];
  hookState.effects = [];
}

function depsChanged(prev: unknown[] | undefined, next: unknown[] | undefined): boolean {
  if (!prev || !next) return true;
  if (prev.length !== next.length) return true;
  return next.some((v, i) => !Object.is(prev[i], v));
}

vi.mock("react", async () => {
  const actual = await vi.importActual<typeof import("react")>("react");
  const recordEffect = (fn: () => void | (() => void), deps?: unknown[]) => {
    const idx = hookState.cursor++;
    const prev = hookState.effects[idx];
    if (!prev || depsChanged(prev.deps, deps)) {
      hookState.effects[idx] = { fn, deps, cleanup: prev?.cleanup };
    }
  };
  return {
    ...actual,
    useState: <T>(init: T | (() => T)) => {
      const idx = hookState.cursor++;
      if (!(idx in hookState.states)) {
        hookState.states[idx] = typeof init === "function" ? (init as () => T)() : init;
      }
      const setter = (next: T | ((prev: T) => T)) => {
        hookState.states[idx] =
          typeof next === "function"
            ? (next as (prev: T) => T)(hookState.states[idx] as T)
            : next;
      };
      return [hookState.states[idx] as T, setter] as const;
    },
    useRef: <T>(init: T) => {
      const idx = hookState.cursor++;
      if (!(idx in hookState.refs)) {
        hookState.refs[idx] = { current: init };
      }
      return hookState.refs[idx] as { current: T };
    },
    useLayoutEffect: recordEffect,
    useEffect: recordEffect,
  };
});

const routerReplaceMock = vi.fn();
let mockSearchParams = new URLSearchParams("");

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: routerReplaceMock }),
  useSearchParams: () => mockSearchParams,
}));

vi.mock("next/link", () => ({
  default: ({ children, href }: { children?: React.ReactNode; href: string }) =>
    React.createElement("a", { href }, children),
}));

vi.mock("@tanstack/react-query", () => ({
  useQuery: () => ({ data: undefined, isLoading: false }),
}));

vi.mock("@/components/layout/AnnouncementBanner", () => ({
  AnnouncementBanner: () => null,
}));
vi.mock("@/components/layout/ToastViewport", () => ({
  ToastViewport: () => null,
}));
vi.mock("@/components/modals/SettingsModal", () => ({
  SettingsModal: () => null,
}));
vi.mock("@/components/shared/PgcBrandMark", () => ({
  PgcBrandBadge: () => null,
}));
vi.mock("../MembershipTab", () => ({
  MembershipTab: () => null,
  PLAN_LABELS: { free: "免费版", pro: "专业版", vip: "尊享版" },
}));
vi.mock("../NotificationsTab", () => ({
  NotificationsTab: () => null,
}));
vi.mock("../QuotaUsageTab", () => ({
  QuotaUsageTab: () => null,
}));
vi.mock("../SecurityDevicesTab", () => ({
  SecurityDevicesTab: () => null,
}));

const logoutMock = vi.fn<() => Promise<{ ok: boolean }>>();
const refreshSessionMock = vi.fn<() => Promise<{ access_token?: string; user?: unknown }>>();

vi.mock("@/lib/api", () => ({
  api: {
    logout: () => logoutMock(),
    refreshSession: () => refreshSessionMock(),
  },
}));

vi.mock("@/lib/accountApi", () => ({
  accountApi: {
    getMembership: vi.fn(),
    getActiveAnnouncements: vi.fn(),
  },
}));

vi.mock("@/stores/useTerminalStore", async () => {
  const actual = await vi.importActual<typeof import("@/stores/useTerminalStore")>(
    "@/stores/useTerminalStore"
  );
  const useAuthStoreProxy = Object.assign(
    <T>(selector?: (s: ReturnType<typeof actual.useAuthStore.getState>) => T) =>
      selector ? selector(actual.useAuthStore.getState()) : actual.useAuthStore.getState(),
    actual.useAuthStore
  );
  const useTerminalStoreProxy = Object.assign(
    <T>(selector?: (s: ReturnType<typeof actual.useTerminalStore.getState>) => T) =>
      selector ? selector(actual.useTerminalStore.getState()) : actual.useTerminalStore.getState(),
    actual.useTerminalStore
  );
  return {
    ...actual,
    useAuthStore: useAuthStoreProxy,
    useTerminalStore: useTerminalStoreProxy,
  };
});

import { AccountShell } from "../AccountShell";
import { useAuthStore } from "@/stores/useTerminalStore";

function findElement(
  node: unknown,
  predicate: (el: React.ReactElement<Record<string, unknown>>) => boolean
): React.ReactElement<Record<string, unknown>> | null {
  if (!node || typeof node !== "object") return null;
  if (Array.isArray(node)) {
    for (const item of node) {
      const hit = findElement(item, predicate);
      if (hit) return hit;
    }
    return null;
  }
  const el = node as React.ReactElement<Record<string, unknown>>;
  if (el.props && predicate(el)) return el;
  if (el.props?.children) {
    return findElement(el.props.children, predicate);
  }
  return null;
}

function renderAndFlush(): React.ReactElement {
  hookState.cursor = 0;
  const prevFns = hookState.effects.map((e) => e?.fn);
  const tree = AccountShell() as React.ReactElement;
  hookState.effects.forEach((entry, i) => {
    if (entry && entry.fn !== prevFns[i]) {
      if (typeof entry.cleanup === "function") entry.cleanup();
      entry.cleanup = entry.fn();
    }
  });
  return tree;
}

describe("AccountShell logout/refresh guard & force_pwd banner", () => {
  beforeEach(() => {
    resetHooks();
    memoryStorage.clear();
    routerReplaceMock.mockReset();
    logoutMock.mockReset();
    refreshSessionMock.mockReset();
    mockSearchParams = new URLSearchParams("");
    useAuthStore.getState().clearAuth();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("awaits api.logout before performLocalLogout and never fires refreshSession on logout", async () => {
    useAuthStore.getState().setAuth(
      { user_id: "u1", username: "trader", display_name: "游资甲", role: "trader" },
      "valid-access-token"
    );

    let resolveLogout!: (v: { ok: boolean }) => void;
    logoutMock.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveLogout = resolve;
        })
    );

    const tree = renderAndFlush();
    const logoutBtn = findElement(
      tree,
      (el) => el.type === "button" && JSON.stringify(el.props.children).includes("退出登录")
    );
    expect(logoutBtn).not.toBeNull();

    (logoutBtn!.props.onClick as () => void)();

    // While api.logout() is still pending, local auth must NOT be cleared yet
    expect(logoutMock).toHaveBeenCalledTimes(1);
    expect(useAuthStore.getState().accessToken).toBe("valid-access-token");

    resolveLogout({ ok: true });
    await new Promise((r) => setTimeout(r, 0));

    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(routerReplaceMock).toHaveBeenCalledWith("/");

    // Simulate React re-render after accessToken -> null before unmount
    renderAndFlush();

    expect(refreshSessionMock).not.toHaveBeenCalled();
    expect(routerReplaceMock).toHaveBeenCalledTimes(1);
    expect(routerReplaceMock).not.toHaveBeenCalledWith("/login?next=/account");
  });

  it("redirects hydrated users directly to /login?next=/account without refreshSession on token loss", () => {
    useAuthStore.getState().setAuth(
      { user_id: "u2", username: "trader2", display_name: "游资乙", role: "trader" },
      "active-token"
    );
    renderAndFlush();

    // Session cleared externally (e.g., WS force_logout or 401 expiry)
    useAuthStore.getState().clearAuth();
    renderAndFlush();

    expect(refreshSessionMock).not.toHaveBeenCalled();
    expect(routerReplaceMock).toHaveBeenCalledWith("/login?next=/account");
  });

  it("calls refreshSession once when mounted unhydrated with no accessToken", async () => {
    refreshSessionMock.mockResolvedValue({ access_token: undefined, user: undefined });
    renderAndFlush();
    await Promise.resolve();

    expect(refreshSessionMock).toHaveBeenCalledTimes(1);
    expect(routerReplaceMock).toHaveBeenCalledWith("/login?next=/account");
  });

  it("hides temporary password top banner once authUser.must_change_password is false even with force_pwd=1", () => {
    mockSearchParams = new URLSearchParams("tab=security&force_pwd=1");
    useAuthStore.getState().setAuth(
      {
        user_id: "u3",
        username: "trader3",
        display_name: "游资丙",
        role: "trader",
        must_change_password: true,
      },
      "tok-3"
    );

    const treeWithTempPwd = renderAndFlush();
    expect(JSON.stringify(treeWithTempPwd)).toContain("当前登录密码为临时密码");

    useAuthStore.getState().setAuth(
      {
        user_id: "u3",
        username: "trader3",
        display_name: "游资丙",
        role: "trader",
        must_change_password: false,
      },
      "tok-3"
    );

    const treeAfterChange = renderAndFlush();
    expect(JSON.stringify(treeAfterChange)).not.toContain("当前登录密码为临时密码");
  });
});
