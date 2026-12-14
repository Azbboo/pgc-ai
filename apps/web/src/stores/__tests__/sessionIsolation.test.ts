import { QueryClient } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { clearQueriesOnUserChange } from "@/components/providers/QueryProvider";
import { layoutPreferences } from "../layoutPreferences";
import { performLocalLogout, useAuthStore, useTerminalStore } from "../useTerminalStore";

const one = { user_id: "one", username: "one", display_name: "甲", role: "trader" };
const two = { ...one, user_id: "two" };
const { setAuth } = useAuthStore.getState();

afterEach(() => {
  performLocalLogout();
  vi.unstubAllGlobals();
});

describe("切换工作台账户", () => {
  it("登录、切号、退出立刻清空查询和写入记录，同一账户续期保留缓存", () => {
    const client = new QueryClient();
    const unsubscribe = clearQueriesOnUserChange(client);
    const key = ["private"];
    client.setQueryData(key, "guest");
    setAuth(one, null);
    expect(client.getQueryData(key)).toBeUndefined();
    client.setQueryData(key, "first");
    client.getMutationCache().build(client, { mutationKey: key });
    setAuth({ ...one }, null);
    expect(client.getQueryData(key)).toBe("first");
    setAuth(two, null);
    expect(client.getQueryData(key)).toBeUndefined();
    expect(client.getMutationCache().getAll()).toHaveLength(0);
    client.setQueryData(key, "second");
    performLocalLogout();
    expect(client.getQueryData(key)).toBeUndefined();
    unsubscribe();
    client.setQueryData(key, "after unmount");
    setAuth(one, null);
    expect(client.getQueryData(key)).toBe("after unmount");
    client.clear();
  });

  it.each(["退出", "切号"])("%s时还原隐私和布局，只删除离开账户的置顶与联动记录", action => {
    const keys = ["pgc_screener_pinned_strategies:v2:", "pgc-group:CN_A:", "pgc-group:US:"];
    const areas = ["localStorage", "sessionStorage"].map(name => {
      const values = new Set(keys.flatMap(key => [key + "one", key + "two"]));
      vi.stubGlobal(name, { removeItem: (key: string) => values.delete(key) });
      return values;
    });
    setAuth(one, null);
    useTerminalStore.setState({
      privacyMode: true, hideIdentity: true, hideSymbols: true, hideResearch: true,
      deskStart: "session", storedLayout: layoutPreferences(useTerminalStore.getState()),
      quoteColumns: { watchlist: { trends: false } },
    });
    setAuth({ ...one }, null);
    expect(useTerminalStore.getState().privacyMode).toBe(true);
    expect(areas[0].size).toBe(6);
    if (action === "退出") performLocalLogout();
    else setAuth(two, null);
    const state = useTerminalStore.getState();
    const cleared = { privacyMode: false, hideIdentity: false, hideSymbols: false, hideResearch: false,
      storedLayout: null, deskStart: "chart", quoteColumns: {} };
    expect(state).toMatchObject(cleared);
    expect(state.quoteColumns).toEqual({});
    expect(useTerminalStore.persist.getOptions().partialize?.(state)).toMatchObject(cleared);
    for (const values of areas) expect(values).toEqual(new Set(keys.map(key => key + "two")));
  });
});
