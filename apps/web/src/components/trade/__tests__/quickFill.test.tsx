import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { type Account, type Journal, type NewFill, type Save } from "../journal";
import { useTradeJournal } from "../useTradeJournal";

const userId = "desk-test";
const event: NewFill = {
  kind: "fill", symbol: "600410.SH", name: "测试标的", side: "buy", price: 12.5,
  quantity: 100, at: "2026-11-23T09:45", fee: null, reason: "", plan: "pool:1", plan_version: "v3",
};

function journal(account: Account, revision: number): Journal {
  return {
    account, revision, book_id: "main", as_of: null, plans: [], daily: {}, fills: [], positions: [],
    cost: 0, unrealized: null, realized: 0, fees_missing: 0,
  };
}

let client: QueryClient;

function mountSave(account: Account, hidden = false): Save {
  let save!: Save;
  function Editor() {
    save = useTradeJournal({ userId, token: "test", account, book: "main", hidden }).save;
    return null;
  }
  client.setQueryData(["trade-journal", userId, account, "main"], journal(account, 7));
  renderToStaticMarkup(<QueryClientProvider client={client}><Editor /></QueryClientProvider>);
  return save;
}

describe("速记与完整账本的保存逻辑", () => {
  beforeEach(() => {
    vi.stubGlobal("React", React);
    vi.stubGlobal("BroadcastChannel", undefined);
    client = new QueryClient();
    useAuthStore.getState().setAuth({ user_id: userId, display_name: "测试", username: userId, role: "member" }, "test");
  });
  afterEach(() => {
    client.clear();
    useAuthStore.getState().clearAuth();
    useTerminalStore.setState({ toasts: [] });
    vi.unstubAllGlobals();
  });

  it.each(["actual", "paper"] as const)("保留 %s 的账本和计划版本，同步主图且阻止重复提交", async (account) => {
    const aggregate = ["trade-journal", userId, "actual"];
    const other = ["trade-journal", "other", "actual"];
    for (const key of [aggregate, other]) client.setQueryData(key, journal("actual", 3));
    const send = vi.fn().mockResolvedValue(Response.json(journal(account, 8)));
    vi.stubGlobal("fetch", send);
    const save = mountSave(account);
    await expect(Promise.all([save(event), save(event)])).resolves.toEqual([true, false]);
    expect(send).toHaveBeenCalledTimes(1);
    const [path, options] = send.mock.calls[0];
    expect(path).toMatch(/\/user\/trades$/);
    expect(options.method).toBe("POST");
    expect(JSON.parse(options.body)).toEqual({ account, book_id: "main", revision: 7, event });
    expect(client.getQueryData(["trade-journal", userId, account, "main"])).toMatchObject({ revision: 8 });
    expect(client.getQueryState(aggregate)?.isInvalidated).toBe(true);
    expect(client.getQueryState(other)?.isInvalidated).toBe(false);
    expect(useTerminalStore.getState().toasts.at(-1)?.tone).toBe("success");
  });

  it("冲突后重新读取账本并刷新关联计划，不自动重试写入", async () => {
    const plans = ["personal-plans", userId];
    client.setQueryData(plans, []);
    const send = vi.fn()
      .mockResolvedValueOnce(Response.json({}, { status: 409 }))
      .mockResolvedValueOnce(Response.json(journal("actual", 9)));
    vi.stubGlobal("fetch", send);
    await expect(mountSave("actual")(event)).resolves.toBe(false);
    expect(send.mock.calls.map(([, opts]) => opts.method ?? "GET")).toEqual(["POST", "GET"]);
    expect(client.getQueryState(plans)?.isInvalidated).toBe(true);
    expect(client.getQueryData(["trade-journal", userId, "actual", "main"])).toMatchObject({ revision: 9 });
  });

  it("隐私遮挡或登出后不得提交", async () => {
    const send = vi.fn();
    vi.stubGlobal("fetch", send);
    await expect(mountSave("actual", true)(event)).resolves.toBe(false);
    const save = mountSave("paper");
    useAuthStore.getState().clearAuth();
    await expect(save(event)).resolves.toBe(false);
    expect(send).not.toHaveBeenCalled();
  });
});
