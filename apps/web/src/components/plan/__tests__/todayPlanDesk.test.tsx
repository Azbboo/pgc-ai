import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FlightDeckBar } from "@/components/layout/FlightDeckBar";
import { WorkspaceTabs } from "@/components/layout/WorkspaceTabs";
import { resolveCnAct } from "@/components/layout/flightDeckModel";
import { pathToView } from "@/lib/routes";
import { deskRequest, todayPlanQuery } from "@/lib/todayPlan";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { TodayPlanWorkspace } from "../TodayPlanWorkspace";
import { TodayPlanRow } from "../TodayPlanRow";
import { TodayPlanLevelEditor } from "../TodayPlanLevelEditor";
import { pastedCodes, visibleRows, type Item } from "../model";

const route = vi.hoisted(() => ({ search: "" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({}), useSearchParams: () => new URLSearchParams(route.search),
}));
vi.mock("react", async (load) => ({
  ...await load<typeof import("react")>(),
  useSyncExternalStore: (_subscribe: unknown, read: () => unknown) => read(),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));
vi.mock("@/hooks/useNarrowScreen", () => ({ useSmallWorkspace: () => false, useNarrowScreen: () => false }));

const first: Item = {
  symbol: "600410.SH", name: "样本一", tier: "watch", sources: ["09:25竞价", "复盘观察"],
  origin_label: "09:25竞价", added_at: null, m_price: 10, auc_pct_chg: 2.35, cur_price: 10.2, after_auc_pct: 2,
  tail_pattern: "TAIL_SURGE", trigger_label: "落入买区", trigger_position: "inside", dist_to_trigger_pct: 0,
  low: 10, high: 11, stop: 9, target: 12, watch_version: "watch-v1",
};
const second: Item = {
  symbol: "000001.SZ", name: "样本二", tier: "ai_pending", sources: ["AI精选"],
  origin_label: "AI精选", added_at: null, trigger_label: "待出价", trigger_position: "waiting",
  dist_to_trigger_pct: null, ai_pick_id: "pick-01",
};
let client: QueryClient;

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  route.search = "symbol=" + first.symbol;
  client = new QueryClient();
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), activeView: "trade" });
  useAuthStore.getState().setAuth({ user_id: "sample", username: "sample", role: "trader", display_name: "样本" }, "local");
  client.setQueryData(todayPlanQuery("sample", "local").queryKey, {
    trade_date: "2026-12-04", auction_phase: "FROZEN_0925", auction_phase_label: "竞价核对",
    items: [first, second], summary: { total: 2, formal_count: 0, watch_count: 1, ai_pending_count: 1, alert_count: 0, auction_ready_count: 1 },
  });
});
afterEach(() => {
  client.clear();
  useAuthStore.getState().clearAuth();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function render(node: React.ReactNode) {
  const spy = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
  const calls = spy.mock.calls.slice();
  spy.mockRestore();
  expect(html).not.toMatch(/<button\b(?:(?!<\/button>)[\s\S])*<button\b|<select\b|NaN|undefined|Infinity/);
  return {
    html,
    click(label: string) {
      const btn = calls.find(([tag, props, ...children]) =>
        tag === "button" && (children.includes(label) || Object.values(props ?? {}).includes(label))
      );
      expect(btn, label).toBeTruthy();
      return (btn![1] as { onClick: () => void }).onClick();
    },
    enter(isComposing: boolean, keyCode: number) {
      const input = calls.find(([tag, props]) => tag === "input" && (props as {role?: string}).role === "combobox");
      const preventDefault = vi.fn();
      (input![1] as { onKeyDown: (event: object) => void }).onKeyDown({
        key: "Enter", nativeEvent: { isComposing, keyCode }, preventDefault,
      });
      return preventDefault.mock.calls.length;
    },
    changeWeight(value: string) {
      const input = calls.find(([tag, props]) => tag === "input" && (props as {max?: number}).max === 100);
      (input![1] as { onChange: (event: object) => void }).onChange({
        target: { value, valueAsNumber: Number(value) },
      });
    },
    submit() {
      const form = calls.find(([tag]) => tag === "form");
      return (form![1] as { onSubmit: (e: {preventDefault: () => void}) => Promise<void> })
        .onSubmit({ preventDefault: vi.fn() });
    },
  };
}

describe("今日预案作战台", () => {
  it("早盘幕内高亮 /trade?tab=plan，持仓与账本归属盘后", () => {
    expect(resolveCnAct(pathToView("/trade"), "tab=plan")).toEqual({ act: "auction" });
    expect(resolveCnAct("trade", "tab=positions")).toEqual({ act: "review" });
    const { html } = render(<WorkspaceTabs>{(controls) =>
      <FlightDeckBar controls={controls} date={{day:null,index:0,endReview:vi.fn()}} onOpenQuickFill={vi.fn()}/>
    }</WorkspaceTabs>);
    expect(html).toMatch(/08:45.*早盘/);
    expect(html).toMatch(/data-act="auction".*<a(?=[^>]*aria-current="page")(?=[^>]*href="\/trade\?tab=plan")[^>]*>今日预案/);
  });
  it("主从详情、来源、尾段和缺价", () => {
    const { html } = render(<TodayPlanWorkspace/>);
    expect(html).toContain("pgc-workspace-bar");
    expect(html).toContain("竞价核对");
    expect(html).toMatch(/预案列表.*个股详情.*<h2>样本一/);
    for (const item of ["09:25竞价", "尾段抢筹", "竞 +2.35%", "竞后 +2.00%", "竞后 —", "AI精选",
      "K 线与战术带", "09:25 竞价轨迹", "龙虎与情报", "便签与档案"]) expect(html).toContain(item);
    useAuthStore.getState().clearAuth();
    const guest = render(<TodayPlanWorkspace/>).html;
    expect(guest).toContain("登录个人账户");
    expect(guest).not.toContain(first.name);
  });
  it("秒搜与粘贴批量加股，缺价排序靠后", () => {
    const symbols = pastedCodes("600410.SH，000001\n  920001,600410.sh");
    expect(symbols).toEqual([first.symbol, "000001", "920001"]);
    expect(deskRequest({kind:"add",body:{symbols}})).toEqual({
      path:"/plans/today-desk/quick-add",method:"POST",body:JSON.stringify({symbols}),
    });
    expect(pastedCodes("股票简称")).toEqual([]);
    expect(visibleRows([second, first], "all", "auction")[0]).toEqual(first);
  });
  it("切股只改变详情，保留、忽略及移出为独立操作", () => {
    const save = vi.fn();
    const select = (s: string) => { route.search = "symbol=" + s; };
    const row = (item: Item) => render(<TodayPlanRow row={item} select={select} save={save} busy={false} selected={false}/>);
    row(second).click(second.symbol);
    expect(save).not.toHaveBeenCalled();
    expect(render(<TodayPlanWorkspace/>).html).toContain("<h2>样本二</h2>");
    row(second).click("保留");
    row(second).click("忽略");
    row(first).click("移出");
    expect(save.mock.calls.map(([change]) => deskRequest(change))).toEqual([
      {method:"POST",path:"/plans/today-desk/000001.SZ/ai-decision",body:'{"decision":"confirm","pick_id":"pick-01"}'},
      {method:"POST",path:"/plans/today-desk/000001.SZ/ai-decision",body:'{"decision":"dismiss","pick_id":"pick-01"}'},
      {method:"DELETE",path:"/plans/today-desk/600410.SH",body:undefined},
    ]);
  });
  it("输入法确认不拦截或提交，普通回车才交给加股逻辑", () => {
    const toolbar = render(<TodayPlanWorkspace/>);
    expect(toolbar.enter(true, 13)).toBe(0);
    expect(toolbar.enter(false, 229)).toBe(0);
    expect(toolbar.enter(false, 13)).toBe(1);
  });
  it("保留小数仓位，保存备注不带入仓位或刷新后的版本", async () => {
    const save = vi.fn();
    const draft = { note: "仅备注", expected_version: "before" };
    const editor = render(<TodayPlanLevelEditor row={{...first, planned_pct: 12.5}} draft={draft}
      edit={vi.fn()} save={save} busy={false}/>);
    expect(editor.html).toMatch(/step="any" value="12.5"/);
    await editor.submit();
    expect(save).toHaveBeenCalledWith({ kind: "levels", symbol: first.symbol, body: draft });
  });
  it("仓位改回原小数后只提交备注", () => {
    const edit = vi.fn();
    const row = { ...first, planned_pct: 12.5 };
    const draft = { note: "仅备注", planned_pct: 20, expected_version: "watch-v1" };
    const editor = render(<TodayPlanLevelEditor row={row} draft={draft} edit={edit} save={vi.fn()} busy={false}/>);
    editor.changeWeight("12.5");
    expect(edit).toHaveBeenCalledWith({ note: "仅备注", expected_version: "watch-v1" });
  });
  it("移出并归档带齐确认时的修订号", () => {
    const archive = [{ plan_id: "a".repeat(32), revision: 1 }, { plan_id: "b".repeat(32), revision: 3 }];
    const request = deskRequest({kind:"remove", symbol:first.symbol, archive});
    const url = new URL(request.path, "https://example.com/");
    expect(url.searchParams.get("formal_revisions")).toBe(archive[0].plan_id + ":1," + archive[1].plan_id + ":3");
  });
  it("原清单保留结案股，重加成功后才丢弃旧草稿", async () => {
    const save = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    const edit = vi.fn();
    const row = { ...first, needs_rejoin: true, watch_version: null, origin_label: "核心计划" };
    const draft = { note: "过期草稿", expected_version: "old" };
    const editor = (busy: boolean) => render(<TodayPlanLevelEditor row={row} draft={draft}
      edit={edit} save={save} busy={busy}/>);
    const badge = render(<TodayPlanRow row={row} selected select={vi.fn()} save={save} busy={false}/>);
    expect(badge.html).toContain("待重加");
    expect(editor(true).html).toMatch(/<button[^>]*disabled[^>]*>重新加入观察/);
    const card = editor(false);
    expect(card.html).not.toMatch(/<form|保存价位|已变化，重读价位/);
    expect(card.html).toContain("已结案或已忽略，原记录保留");
    await card.click("重新加入观察");
    expect(edit).not.toHaveBeenCalled();
    await card.click("重新加入观察");
    expect(edit).toHaveBeenCalledWith(null);
    expect(save).toHaveBeenCalledWith({ kind: "add", body: { symbols: [first.symbol], origin_tag: "核心计划" } });
  });
  it("缺少可编辑版本时也只显示重加入口，新版本解锁价位表单", () => {
    const show = (row: Item) => render(<TodayPlanLevelEditor row={row} draft={null}
      edit={vi.fn()} save={vi.fn()} busy={false}/>).html;
    expect(show({ ...first, watch_version: null })).toContain("重新加入观察");
    expect(show({ ...first, needs_rejoin: true })).not.toContain("保存价位");
    expect(show({ ...first, needs_rejoin: false, watch_version: "new" })).toContain("保存价位");
  });
  it("改价保存后才结束编辑", async () => {
    const save = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    const edit = vi.fn();
    const draft = { low: 10.1, note: "等缩量" };
    const form = render(<TodayPlanLevelEditor row={first} draft={draft} edit={edit} save={save} busy={false}/>);
    expect(form.html).toContain('value="11"');
    await form.submit();
    expect(edit).not.toHaveBeenCalled();
    await form.submit();
    expect(edit).toHaveBeenCalledWith(null);
    expect(deskRequest(save.mock.calls[0][0])).toEqual({
      path: "/plans/today-desk/600410.SH/levels", method:"PATCH", body:JSON.stringify({ ...draft, expected_version: "watch-v1" }),
    });
  });
});
