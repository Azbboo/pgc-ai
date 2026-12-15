import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { FollowsNotificationTab } from "../FollowsNotificationTab";

const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const author = { follow_id: "f1", target_type: "KOL", target_key: "a", target_name: "样本选手" } as const;
const common = { user_id: "sample", note: "", last_seen_at: "", created_at: "" };
const data: React.ComponentProps<typeof FollowsNotificationTab>["data"] = {
  follows: [
    { ...common, ...author },
    { ...common, follow_id: "f2", target_type: "STOCK", target_key: "600410.SH", target_name: "样本股票" },
    { ...common, follow_id: "f3", target_type: "SEAT", target_key: "s1", target_name: "样本营业部" },
  ],
  events: [{
    ...author, event_id: "e1", event_kind: "KOL_REVIEW", symbol: "600410.SH", stock_name: "样本股票",
    title: "新增实盘点评", summary: "", source: "", source_url: "", stance: "", event_time: "2026-12-11T09:26:00", is_unread: true,
  }],
  unreadCount: 1, unreadByFollow: { f1: 1 }, isLoading: false, isError: false,
  markRead: vi.fn(), removeFollow: vi.fn(), refetch: vi.fn(),
};

beforeEach(() => vi.stubGlobal("React", React));
afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

function text(node: React.ReactNode): string {
  if (Array.isArray(node)) return node.map(text).join("");
  if (React.isValidElement<{ children?: React.ReactNode }>(node)) return text(node.props.children);
  return String(node ?? "");
}

// 在同一渲染周期内依次切换视图和类别，保留最终一组按钮的真实处理函数。
function render(...steps: string[]) {
  const spy = vi.spyOn(React, "createElement");
  function button(label: string) {
    const buttons = spy.mock.calls.filter(([tag]) => tag === "button");
    const entry = buttons.find(([, , ...children]) => text(children) === label) ??
      buttons.find(([, , ...children]) => text(children).includes(label));
    if (!entry) throw Error("未找到按钮 " + label);
    return entry[1] as { onClick: () => void };
  }
  function Probe() {
    spy.mockClear();
    const view = FollowsNotificationTab({ data });
    const next = steps.shift();
    if (next) button(next).onClick();
    return view;
  }
  const html = renderToStaticMarkup(<Probe />);
  return { html, button };
}

it("最新动态保留选手入口，关联个股另行查看，支持单条关注和全部已读", () => {
  const close = vi.spyOn(useTerminalStore.getState(), "closeNotificationDrawer").mockImplementation(vi.fn());
  const preview = vi.spyOn(useTerminalStore.getState(), "openQuickView").mockImplementation(vi.fn());
  const { html, button } = render();
  expect(html).toMatch(/最新动态.*\(1\).*管理关注.*\(3\).*新增实盘点评/);
  button("样本选手").onClick();
  expect(close).toHaveBeenCalledOnce();
  expect(push).toHaveBeenCalledWith("/intel?tab=kol");
  button("样本股票").onClick();
  expect(preview).toHaveBeenCalledWith("600410.SH");
  button("全部标为已读").onClick();
  expect(data.markRead).toHaveBeenCalledWith();
  render("管理关注", "实盘选手").button("标为已读").onClick();
  expect(data.markRead).toHaveBeenCalledWith("f1");
});

it("切换管理关注沿用类别，席位打开档案并可取消关注", () => {
  const dossier = vi.spyOn(useTerminalStore.getState(), "openSeatDossier").mockImplementation(vi.fn());
  const { html, button } = render("游资席位", "管理关注");
  expect(html).toMatch(/最新动态.*\(0\).*管理关注.*\(1\).*样本营业部/);
  expect(html).not.toMatch(/样本选手|样本股票|新增实盘点评/);
  button("样本营业部").onClick();
  expect(dossier).toHaveBeenCalledWith("样本营业部");
  button("取消关注").onClick();
  expect(data.removeFollow).toHaveBeenCalledWith("f3", "样本营业部");
});
