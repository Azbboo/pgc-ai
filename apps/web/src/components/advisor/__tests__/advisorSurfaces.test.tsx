import { state, stock, user, view } from "./advisorFixtures";
import React from "react";
import { expect, it, vi } from "vitest";
import { useAuthStore } from "@/stores/useTerminalStore";
import { useResearchDrafts } from "@/stores/researchDrafts";
import { draftKey } from "@/components/research/notebookModel";
import { WarRoomConclusionPane } from "@/components/agent/WarRoomConclusionPane";
import type { AgentPickItem } from "@/types/tradingAgent";
import { Reply } from "@/components/workstation/CopilotReply";
import { streamDiagnosis } from "@/components/workstation/copilotStream";

it("副驾驶增量、最终回答、复制与存入草稿保留证券简称并清除技术用语", () => {
  const names = "建筑工程、工程机械、海油工程（600583）、通信工程、生物工程";
  const msg = {
    id: "engineering",
    role: "assistant" as const,
    agent: "参谋",
    ts: "10:25",
    symbol: "600583.SH",
    engineMode: "大模型",
    content: names + "。日内 LIVE 跟踪，Rolling 20D 区间，Stage 3，SLOT，D3，Treemap，JWT，工程，研发工程，工程架构。",
  };
  const render = (inProgress: boolean) =>
    view(<Reply msg={msg} source="大模型" inProgress={inProgress} latest name="海油工程" />);
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  const delta = render(true);
  const final = render(false);
  final.click("复制");
  const archive = vi
    .mocked(React.createElement)
    .mock.calls.find(([, , ...children]) => children.includes("存入研究档案"));
  const link = archive?.[1] as { onClick: () => void };
  link.onClick();
  const evidence = useResearchDrafts.getState().bySymbol[draftKey(msg.symbol, "general")].evidence;
  expect(writeText).toHaveBeenCalledTimes(1);
  const copied = writeText.mock.calls[0][0] as string;
  expect(evidence).toContain(copied);
  for (const value of [delta.html, final.html, copied, evidence]) {
    const text = value.replace(/<[^>]+>/g, "");
    expect(text).toContain(names);
    const other = text.replace(names, "").replace("海油工程", "");
    expect(other).not.toMatch(/LIVE|Rolling 20D|Stage 3|SLOT|D3|Treemap|JWT|工程/i);
    expect(text).toContain("盘中实时");
  }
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
