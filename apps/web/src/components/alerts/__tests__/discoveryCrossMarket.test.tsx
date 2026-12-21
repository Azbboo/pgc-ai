import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { DiscoveryFeed } from "../DiscoveryFeed";
import { AlertInbox } from "../AlertInbox";
import { overnightTrends } from "../OvernightUsTrendsStrip";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/" }));
vi.mock("../TrackingUpdates", () => ({ TrackingUpdates: () => null }));
const day = "2026-12-18";
const sector = "SUB:CYBERSEC";
const href = "/theme?panel=subtheme&subtheme=SUB:CYBERSEC";
const trend = {
  subtheme_code: sector, subtheme_name: "网络安全", active: true, ret_1d: null, ret_5d: 2.2, ret_20d: null,
  name_cn: "网络安全基金", us_trade_date: "2026-12-17", source: "Yahoo", symbol: "CIBR",
  leaders: [{ symbol: "CRWD", name_cn: "众击", ret_1d: 3.4, ret_5d: null, ret_20d: null, source: null, us_trade_date: null }],
};
const finding = {
  sector, day, kind: "sector", id: "sector", receipt: "receipt", title: "网络安全初动", basis: "资金流入",
  caution: "核对量能", source: "收盘", symbols: ["002268.SZ", "688561.SH", "002439.SZ", "300369.SZ"], matched: [],
};
let client: QueryClient;
beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  useAuthStore.getState().setAuth({ user_id: "one", username: "a", role: "trader", display_name: "甲" }, "fixture");
  client = new QueryClient();
  client.setQueryData(["member-inbox", "one", "CN_A", "discoveries"], {
    day, limit: 5, items: [finding], archive: [], overnight: { items: [], us_sector_trends: [trend] },
  });
});
afterEach(() => {
  client.clear();
  useAuthStore.getState().clearAuth();
  useTerminalStore.setState(useTerminalStore.getInitialState());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
function render(node: React.ReactNode) {
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
  expect(html.replace(/<[^>]*>/g, "")).not.toMatch(/SUB:|NaN|Infinity|undefined|Yahoo|\[object Object\]/);
  return html.replaceAll("&amp;", "&");
}

it("隔夜无新闻仍显示有效美股行情，活跃优先，缺单日不补零", () => {
  const html = render(<DiscoveryFeed morning />);
  expect(html).toMatch(/隔夜美股板块风向.*2026-12-17.*网络安全.*CIBR.*—.*\+2.2%.*CRWD.*\+3.4%.*暂无新增隔夜新闻线索/);
  expect(html).toContain(href + "&day=" + day);
  expect(html).not.toContain("收盘记录不足");
  expect(overnightTrends([trend, { ...trend, ret_1d: -9, active: false }, { ...trend, ret_5d: null },
    { ...trend, ret_1d: -3 }]).map((r) => r.ret_1d)).toEqual([-3, null, -9]);
});

it("主动发现展开后可核对赛道与前三只非自选代表股，并保留处理入口", () => {
  const spy = vi.spyOn(React, "createElement");
  expect(render(<DiscoveryFeed />)).not.toContain("核对细分赛道");
  const [Entry, props] = spy.mock.calls.find(([, p]) => p && "item" in p && p.item === finding)!;
  function Expand() {
    const article = (Entry as React.FunctionComponent)(props!) as React.ReactElement<{ children: React.ReactElement[] }>;
    const button = article.props.children[0] as React.ReactElement<{ "aria-expanded": boolean; onClick: () => void }>;
    if (!button.props["aria-expanded"]) button.props.onClick();
    return article;
  }
  const html = render(<Expand />);
  expect(html).toContain(">初动<");
  expect(html).toContain(href + "&day=" + day);
  expect(html).toMatch(/核对细分赛道.*002268.SZ.*688561.SH.*002439.SZ.*写下判断.*再确认后提醒.*暂不关注/);
  expect(html).not.toMatch(/300369.SZ|level=CONCEPT|与你的自选/);
});

it.each([day, undefined])("赛道初动提醒跳转，日期 %s", (date) => {
  const item = { source: "ignition", day: date, sector, priority: 3, name: sector, id: "new", message: "核对网络安全" };
  client.setQueryData(["member-inbox", "one", "CN_A", "items", "all"], {
    pages: [{ policy: { settings: {} }, items: [item] }], pageParams: [""],
  });
  const elements = vi.spyOn(React, "createElement");
  expect(render(<AlertInbox market="CN_A" />)).toContain("赛道初动");
  const entry = elements.mock.calls.find(([tag, props]) => tag === "button" && props && "className" in props && props.className === "block w-full space-y-1 text-left");
  (entry![1] as { onClick: () => void }).onClick();
  expect(push).toHaveBeenLastCalledWith(href + (date ? "&day=" + date : ""));
});

it.each(["privacyMode", "hideSymbols", "hideResearch"])("开启%s时不显示已缓存的个人线索", (key) => {
  useTerminalStore.setState({ [key]: true });
  expect(render(<DiscoveryFeed />)).toBe("");
});
