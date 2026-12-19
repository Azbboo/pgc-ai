import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { AdvisorThoughtState } from "../advisorTypes";
vi.mock("next/navigation", () => ({ useRouter: () => ({}), useSearchParams: () => new URLSearchParams() }));
export const user = { user_id: "a", display_name: "甲", username: "alpha", role: "trader" as const };
export const stock = { symbol: "600410.SH", name: "样本" };
export const state: AdvisorThoughtState = {
  statusLabel: "正在核对资金",
  thought: "核对承接与量能",
  deepConsult: true,
  toolSteps: [
    { ok: true, tool: "price", label: "日线" },
    { ok: false, tool: "news", label: "公告" },
  ],
  sources: [{ title: "新订单", published_at: "2026-12-11T08:11:00", source_label: "公告", snippet: "合同" }],
  debateViews: [
    { role: "bull", source: "llm", text: "承接充足" },
    { role: "bear", source: "llm", text: "动能下降" },
  ],
  verdict: { stance: "临界观察", trigger: "放量", invalidation_rule: "跌破前低", counter: "业绩预亏" },
  actionCards: [
    { ...stock, type: "add_plan", strike_low: 9, strike_high: 10, stop_price: 8, target_price: 12 },
    { ...stock, type: "tactical_band", low: 9, high: 10, stop: 8, target: 12 },
    { ...stock, type: "monitor_rule", rule_type: "PRICE_ABOVE", threshold: 10 },
    { ...stock, type: "research_thesis", title: "订单", thesis: "需求转暖", counter: "订单减少", evidence: "公告" },
  ],
  memoryPrompts: [{ title: "纪律", lesson_type: "PREFERENCE", lesson_text: "我不追高" }],
};
export const info = {
  reason_code: "timeout",
  reason_cn: "响应超时，本次未扣除算力点",
  retryable: true,
  facts_snapshot: { trade_date: "2026-12-11", price: 10.8, position_cap_pct: 25, ma5: NaN },
};
export let client: QueryClient;
beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), pushToast: vi.fn() });
  useAuthStore.getState().setAuth(user, "local");
  client = new QueryClient();
});
afterEach(() => {
  client.clear();
  useAuthStore.getState().clearAuth();
  useTerminalStore.setState(useTerminalStore.getInitialState());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
export function view(child: React.ReactNode) {
  const spy = vi.spyOn(React, "createElement");
  spy.mockClear();
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>{child}</QueryClientProvider>);
  expect(html).not.toMatch(/<select|<button\b(?:(?!<\/button>)[\s\S])*<button|NaN|undefined|Infinity|\[object Object\]/);
  expect(html.replace(/<[^>]+>/g, "")).not.toMatch(
    /DuckDB|Redis|PostgreSQL|FastAPI|WebSocket|MeoZ|Tavily|Bocha|OPRA|Polygon|Massive|ARB_0\d|Layer-1|VWAP|VBP|SOP|API|JSON|VCP/i
  );
  function click(label: string) {
    const button = spy.mock.calls.find(([tag, , ...children]) => tag === "button" && children.includes(label));
    expect(button, label).toBeTruthy();
    const props = button?.[1] as { onClick: () => void; disabled?: boolean };
    expect(props.disabled).toBeFalsy();
    props.onClick();
  }
  return { html, click };
}
