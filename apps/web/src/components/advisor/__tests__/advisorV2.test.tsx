import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { WarRoomConclusionPane } from "@/components/agent/WarRoomConclusionPane";
import type { AgentPickItem } from "@/types/tradingAgent";
import { Reply } from "@/components/workstation/CopilotReply";
import { streamDiagnosis } from "@/components/workstation/copilotStream";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { AdvisorControlStrip } from "../AdvisorControlStrip";
import { AdvisorThinkingBlock } from "../AdvisorThinkingBlock";
import { AdvisorDebateCards } from "../AdvisorDebateCards";
import { AdvisorDegradedBanner } from "../AdvisorDegradedBanner";
import { AdvisorActionCards } from "../AdvisorActionCards";
import { lenses, type AdvisorThoughtState } from "../advisorTypes";
import { ApiError } from "@/lib/httpClient";
import * as changes from "@/lib/memberChanges";
import * as writes from "../advisorWrites";

vi.mock("next/navigation", () => ({ useRouter: () => ({}), useSearchParams: () => new URLSearchParams() }));
const user = { user_id: "a", display_name: "甲", username: "alpha", role: "trader" as const };
const stock = { symbol: "600410.SH", name: "样本" };
const state: AdvisorThoughtState = {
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
const info = {
  reason_code: "timeout",
  reason_cn: "响应超时，本次未扣除算力点",
  retryable: true,
  facts_snapshot: { trade_date: "2026-12-11", price: 10.8, position_cap_pct: 25, ma5: NaN },
};
let client: QueryClient;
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
function view(child: React.ReactNode) {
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

it("切换四个视角与并行会诊，仅向非遮挡会员展示已加载的个人资料", () => {
  const onLens = vi.fn(),
    onDeep = vi.fn();
  const render = (member: boolean) =>
    view(
      <AdvisorControlStrip
        lens="balanced"
        onLens={onLens}
        deepConsult={false}
        onDeep={onDeep}
        authenticated={member}
        badges={["actual", "plan"]}
      />
    );
  const { html, click } = render(true);
  expect(html).toContain("已接入持仓 · 今日预案");
  for (const [lens, [label]] of Object.entries(lenses)) {
    click(label);
    expect(onLens).toHaveBeenLastCalledWith(lens);
  }
  click("深度多空会诊");
  expect(onDeep).toHaveBeenCalledWith(true);
  expect(render(false).html).not.toContain("已接入");
  for (const key of ["hideResearch", "hideSymbols", "privacyMode"]) {
    useTerminalStore.setState({ ...useTerminalStore.getInitialState(), [key]: true });
    expect(render(true).html).not.toContain("已接入");
  }
});
it("折叠区保留核验步骤、思考、缺数状态和来源时间", () => {
  const { html } = view(<AdvisorThinkingBlock state={state} busy />);
  expect(html).toMatch(
    /<details.*<summary.*正在核对资金.*已核验.*日线.*资料不足.*公告.*核对承接与量能.*2026-12-11 08:11.*公告.*新订单/
  );
});
it("降级展示客观快照并直接重试", () => {
  const retry = vi.fn();
  const { html, click } = view(<AdvisorDegradedBanner info={info} retry={retry} />);
  expect(html).toMatch(/响应超时.*<details.*基础数据速览.*2026-12-11.*10.8.*25%/);
  click("重试");
  expect(retry).toHaveBeenCalledOnce();
});
it("主裁判定独立展示，会诊另需双方真实论据", () => {
  const show = (s: AdvisorThoughtState) => view(<AdvisorDebateCards state={s} />).html;
  expect(show(state)).toMatch(/临界观察.*跌破前低.*多头主攻视角.*承接充足.*空头风控反证.*动能下降/);
  for (const html of [show({ ...state, deepConsult: false }), show({ ...state, debateViews: state.debateViews?.slice(1) })]) {
    expect(html).toMatch(/立场判定.*临界观察.*触发价位.*放量.*失效证伪.*跌破前低.*反方风险.*业绩预亏/);
    expect(html).not.toMatch(/多头主攻视角|空头风控反证/);
  }
  expect(show({ ...state, deepConsult: false, verdict: undefined })).toBe("");
  expect(show({ ...state, verdict: undefined })).toMatch(/多头主攻视角.*空头风控反证/);
  expect(show({ ...state, degraded: info })).toBe("");
});
it.each(["该股已有正式预案，请先核对价位", "本月额度已用完（8/8）"])("行动卡展示业务原因 %s，隐藏异常细节", async (title) => {
  const fail = vi.spyOn(writes, "applyAdvisorCard").mockRejectedValueOnce(new ApiError(title, 409));
  const click = () => view(<AdvisorActionCards state={state} here />).click("+ 加入今日预案");
  click();
  const toast = useTerminalStore.getState().pushToast;
  await vi.waitFor(() => expect(toast).toHaveBeenCalledWith({ title, tone: "warn" }));
  fail.mockRejectedValueOnce(new Error("请求失败 https://unit.invalid/path"));
  click();
  await vi.waitFor(() => expect(toast).toHaveBeenLastCalledWith({ title: "预案未完整同步，请到今日预案核对", tone: "warn" }));
});
it("所有卡片只经点击确认，忽略不请求，习惯保存和删除调用本人接口", async () => {
  const save = vi.spyOn(writes, "applyAdvisorCard").mockResolvedValue();
  const fetcher = vi.fn(async () => Response.json({ memory_id: "m", deleted: true }));
  vi.stubGlobal("fetch", fetcher);
  const render = () => view(<AdvisorActionCards state={state} here />);
  render().click("忽略");
  expect(fetcher).not.toHaveBeenCalled();
  expect(save).not.toHaveBeenCalled();
  ["+ 加入今日预案", "落图战术带", "设盯盘提醒", "存为研究论点"].forEach((label, i) => {
    render().click(label);
    expect(save).toHaveBeenNthCalledWith(i + 1, client, state.actionCards?.[i], true);
  });
  render().click("确认记住");
  await vi.waitFor(() => expect(fetcher).toHaveBeenCalledOnce());
  expect(fetcher).toHaveBeenCalledWith(
    expect.stringMatching(/trading-agent\/memories$/),
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify(state.memoryPrompts?.[0]),
    })
  );
  await tradingAgentApi.deleteMemory("m", "local");
  expect(fetcher).toHaveBeenLastCalledWith(
    expect.stringMatching(/memories\/m$/),
    expect.objectContaining({ method: "DELETE" })
  );
  useTerminalStore.setState({ privacyMode: true });
  expect(render().html).toContain("已暂停保存");
  expect(render().html).not.toContain("<button");
  useTerminalStore.setState({ privacyMode: false });
  useAuthStore.getState().clearAuth();
  expect(render().html).toContain("登录后确认建议");
});
it("落图只填草稿，价格失序与遮挡状态阻断操作", async () => {
  const seed = vi.fn();
  useTerminalStore.setState({ openTacticalSeed: seed });
  const band = { ...stock, type: "tactical_band" as const, low: 9, high: 10, stop: 8, target: 12 };
  await expect(writes.applyAdvisorCard(client, { ...band, stop: 10 }, true)).rejects.toThrow();
  expect(seed).not.toHaveBeenCalled();
  await writes.applyAdvisorCard(client, band, true);
  expect(seed).toHaveBeenCalledWith(expect.objectContaining({ symbol: stock.symbol, navigate: false }));
  useTerminalStore.setState({ hideResearch: true });
  await expect(writes.applyAdvisorCard(client, band, true)).rejects.toThrow();
  expect(seed).toHaveBeenCalledOnce();
});
it("精选优先展示四要素，历史批次沿用原结论", () => {
  const pick = {
    ...stock,
    setup_type: "PULLBACK_DIP",
    setup_label: "分歧低吸",
    setup_reason: "支撑",
    pick_id: "p",
    trade_date: "2026-12-11",
    grade: "A",
    bull_points: [],
    risk_counterpoints: [],
    strike_low: 9,
    strike_high: 10,
    stop_price: 8,
    target_price: 12,
    conviction_summary: "旧批次结论",
  } as unknown as AgentPickItem;
  const action = vi.fn();
  function show(four_elements?: AgentPickItem["quant_facts"]["four_elements"]) {
    return view(
      <WarRoomConclusionPane
        selectedPick={{ ...pick, quant_facts: { price: 10, four_elements } }}
        selectedCatalyst={null}
        stockVerdict={null}
        focusedName=""
        focusedSymbol=""
        actingKey=""
        onPickAction={action}
        onDirectAddPool={action}
        onDirectAddWatchlist={action}
        onInspectStock={action}
        onJumpWatchChart={action}
        onAskFocusedStock={action}
        onAskPrompt={action}
      />
    ).html;
  }
  expect(show()).toContain("旧批次结论");
  const html = show({
    core_catalyst: "中标",
    structure_entry: "回踩",
    capital_verify: "机构买入",
    fatal_counterpoint: "跌破前低",
  });
  expect(html).toMatch(/核心催化.*中标.*结构买点.*回踩.*资金验证.*机构买入.*唯一致命反证.*跌破前低/);
  expect(html).not.toContain("旧批次结论");
});
it("首页诊股静默刷新一次，消费增量事件并阻断切号后的回包", async () => {
  const frames = [
    { heartbeat: { label: "推演中" } },
    { thought: { text: "核对" } },
    { tool_step: state.toolSteps?.[0] },
    { action_card: state.actionCards?.[0] },
    { debate_view: state.debateViews?.[0] },
    { memory_prompt: state.memoryPrompts?.[0] },
    { delta: "结论" },
    { done: { reply: "结论", sources: state.sources } },
    { meta: { engine_mode: "实战参谋" } },
  ];
  const response = () =>
    new Response(frames.map((f) => "data: " + JSON.stringify(f) + "\n\n").join("") + "data: [DONE]\n\n");
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(new Response("", { status: 401 }))
    .mockResolvedValueOnce(Response.json({ user, access_token: "fresh" }))
    .mockResolvedValueOnce(response());
  vi.stubGlobal("fetch", fetcher);
  const update = vi.fn(),
    signal = new AbortController().signal;
  await streamDiagnosis({ lens: "trend_chan" }, "local", signal, update);
  expect(fetcher).toHaveBeenCalledTimes(3);
  expect(update).toHaveBeenCalledWith(
    "结论",
    undefined,
    expect.objectContaining({
      thought: "核对",
      statusLabel: "推演中",
      sources: state.sources,
      memoryPrompts: state.memoryPrompts,
      actionCards: state.actionCards?.slice(0, 1),
    })
  );
  update.mockClear();
  fetcher.mockImplementationOnce(async () => {
    useAuthStore.getState().clearAuth();
    return response();
  });
  await expect(streamDiagnosis({}, "fresh", signal, update)).rejects.toThrow();
  expect(update).not.toHaveBeenCalled();
});

it("硬否决时旧版文字点位也不能绕过风控落图", () => {
  const msg = {
    id: "m",
    role: "assistant" as const,
    agent: "参谋",
    ts: "09:27",
    symbol: stock.symbol,
    engineMode: "大模型",
    content: "低吸位23.48，止损22，目标26",
  };
  const render = (allowNewBuy: boolean) =>
    view(<Reply msg={{ ...msg, allowNewBuy }} source="大模型" inProgress={false} latest livePrice={23.48} name="样本" />)
      .html;
  expect(render(true)).toContain("落入战术带");
  expect(render(false)).not.toContain("落入战术带");
});
it("确认后按版本补齐价位，单价与双价走对应提醒入口，研究只刷新本人笔记", async () => {
  const replies = [
    {},
    { items: [{ ...stock, tier: "watch", watch_version: "v1" }] },
    { has_formal_plan: false },
    { rule_id: "single" },
    { rules: [{ rule_id: "pair" }] },
    { notes: [{ title: "新论点" }] },
  ];
  const fetcher = vi.fn(async (_url: string, _init: RequestInit) => Response.json(replies.shift()));
  vi.stubGlobal("fetch", fetcher);
  const cards = state.actionCards!;
  await writes.applyAdvisorCard(client, cards[0], true);
  await writes.applyAdvisorCard(client, cards[2], true);
  expect(useTerminalStore.getState().monitorRules[0].rule_id).toBe("single");
  await writes.applyAdvisorCard(
    client,
    { ...stock, type: "monitor_rule", rule_type: "PRICE_ABOVE", threshold: 10, stop_price: 9 },
    true
  );
  expect(useTerminalStore.getState().monitorRules[0].rule_id).toBe("pair");
  const publish = vi.spyOn(changes, "publishMemberChange");
  const keys = [["research-events", "a", stock.symbol], ["user", "a", "tracking-updates"]];
  for (const key of keys) client.setQueryData(key, []);
  const other = ["research-events", "b", stock.symbol];
  client.setQueryData(other, []);
  await writes.applyAdvisorCard(client, cards[3], true);
  expect(publish).toHaveBeenCalledWith("a", "research");
  for (const key of keys) expect(client.getQueryState(key)?.isInvalidated).toBe(true);
  expect(client.getQueryState(other)?.isInvalidated).toBe(false);
  expect(client.getQueryData(["user", "a", "notebook"])).toEqual({ notes: [{ title: "新论点" }] });
  const calls = fetcher.mock.calls;
  expect(calls.map(([url]) => url.split("/api/v1")[1])).toEqual([
    "/plans/today-desk/quick-add",
    "/plans/today-desk",
    "/plans/today-desk/600410.SH/levels",
    "/monitor/rules",
    "/monitor/price-pair",
    "/user/research-notes?include_shared=false",
  ]);
  expect(JSON.parse(String(calls[2][1].body))).toMatchObject({
    expected_version: "v1",
    stop: 8,
    low: 9,
    high: 10,
    target: 12,
  });
});
