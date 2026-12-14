import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { performLocalLogout, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { Fill, Journal } from "@/components/trade/journal";
import { ReviewDayFillsCard } from "../ReviewDayFillsCard";

const day = "2026-12-11";
const owner = "review-member";
const key = ["trade-journal", owner, "actual"];
let client: QueryClient;

function fill(seq: number, fields: Partial<Fill> = {}): Fill {
  return {
    seq, symbol: "600410.SH", name: "测试股票", at: day + "T09:31:00", price: 23.48, side: "buy",
    quantity: 200, fee: null, reason: "", realized: null, plan: "", note: "", lesson: "",
    discipline: "", mistake: "", ...fields,
  };
}
function seed(fills: Fill[], account: Journal["account"] = "actual") {
  const data: Journal = {
    account, fills, revision: 1, as_of: null, daily: {}, plans: [], positions: [],
    cost: 0, realized: 0, unrealized: null, fees_missing: 0,
  };
  client.setQueryData(key, data);
}
function render() {
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ReviewDayFillsCard tradeDate={day} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  client = new QueryClient();
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), activeView: "review" });
  useAuthStore.getState().setAuth({ user_id: owner, display_name: "测试", username: owner, role: "member" }, "test");
});
afterEach(() => {
  client.clear();
  performLocalLogout();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("盘后当日成交与计划执行", () => {
  it("仅取选定交易日，加载中和读取失败不显示空仓提示", () => {
    expect(render()).toContain("正在核对实盘成交");
    seed([fill(1, { at: "2026-12-10T10:00" })]);
    const html = render();
    expect(html).toContain("暂无已记录实盘成交");
    expect(html).toContain("速记补录");
    expect(html).toContain("/trade?tab=fills");
    expect(html).not.toContain("测试股票");
    seed([fill(1)], "paper");
    expect(render()).toContain("暂时无法读取实盘成交");
    expect(render()).not.toContain("测试股票");
  });
  it("核对原计划和快照、纪律、错误与文字复盘，不计入其他日期", () => {
    seed([
      fill(1, { plan: "book:1", discipline: "planned" }),
      fill(2, { plan_snapshot: { source: "个人", goal: "等待回落" }, discipline: "adapted", side: "sell" }),
      fill(3, { discipline: "unplanned", mistake: "size" }),
      fill(4, { mistake: "timing" }),
      fill(5, { note: "回顾" }),
      fill(6, { note: "  " }),
      fill(7, { at: "2026-12-10T13:00", name: "前日标的" }),
    ]);
    const html = render();
    expect(html).toMatch(/实盘成交.*6 笔.*关联计划.*2\/6.*计划外 4.*按计划 \/ 偏离.*1 \/ 3.*已写复盘.*5\/6/);
    expect(html).toMatch(/09:31.*测试股票.*600410.*买入.*23.48 × 200 股.*关联计划.*按计划执行.*看图核对/);
    expect(html).toMatch(/卖出.*依据新信息调整.*计划外操作.*仓位管理.*时机判断/);
    expect(html).not.toMatch(/前日标的|查看全部/);
    expect(client.getQueryCache().getAll()).toHaveLength(1);
  });
  it("超过六笔时只显示六行，保留完整账本入口", () => {
    seed(Array.from({ length: 9 }, (_, i) => fill(i)));
    const html = render();
    expect(html.match(/看图核对/g)).toHaveLength(6);
    expect(html).toContain("查看全部 9 笔");
  });
  it.each(["privacyMode", "hideSymbols", "hideResearch"])("%s 遮挡时没有面板或查询", (flag) => {
    useTerminalStore.setState({ [flag]: true });
    expect(render()).toBe("");
    expect(client.getQueryCache().getAll()).toHaveLength(0);
  });
  it("游客只显示登录入口，不读取前一个账户的缓存", () => {
    seed([fill(1)]);
    performLocalLogout();
    const html = render();
    expect(html).toContain("登录后可在盘后总览直接核对当日成交与计划执行偏离");
    expect(html).toContain(">登录</button>");
    expect(html).not.toMatch(/测试股票|速记补录|当日实盘执行速览/);
    expect(client.getQueryCache().getAll()).toHaveLength(1);
  });
});
