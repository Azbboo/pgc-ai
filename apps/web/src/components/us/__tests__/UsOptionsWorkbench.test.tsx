import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { UsOptionsWorkbench } from "../UsOptionsWorkbench";

const quotes = vi.hoisted(() => vi.fn());
vi.mock("../useUsOptionQuotes", () => ({ useUsOptionQuotes: quotes }));
vi.mock("../UsElitePoolPane", () => ({ UsElitePoolPane: () => null }));
vi.mock("../UsCopilotPane", () => ({ UsCopilotPane: () => null }));
vi.mock("../UsUnderlyingKlineChart", () => ({ UsUnderlyingKlineChart: () => "标的图占位" }));
vi.mock("../UsOptionTChain", () => ({ UsOptionTChain: () => "期权链占位" }));
vi.mock("../StructureStudy", () => ({ StructureStudy: () => "结构占位" }));
vi.mock("../OptionTermTooltip", () => ({ OptionTermTooltip: () => null }));

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  useTerminalStore.setState({ usSelectedSymbol: "NVDA", usChainView: "balanced", usRightTab: "copilot" });
});
afterEach(() => {
  useTerminalStore.setState(useTerminalStore.getInitialState());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function render(overrides = {}) {
  quotes.mockReturnValue({
    universe: {}, allowed: true, bundle: { name_cn: "英伟达", bars: [] }, chain: { contracts: [] },
    loadingQuote: false, loadingChain: false, refresh: vi.fn(), ...overrides,
  });
  return renderToStaticMarkup(<UsOptionsWorkbench />);
}

it("only shows one guide when both sides are empty", () => {
  const html = render();
  expect(html.match(/aria-label="行情指引"/g)).toHaveLength(1);
  expect(html).toMatch(/NVDA 英伟达.*进入策略沙盘.*核对证券目录.*重试/);
  expect(html).toContain("/us/stocks?zone=directory&amp;us=NVDA");
  expect(html).not.toMatch(/标的图占位|期权链占位/);
});
it.each([
  { loadingQuote: true }, { loadingChain: true }, { bundle: { bars: [{}] } }, { chain: { contracts: [{}] } },
])("retains the chart and chain with data or pending requests %j", (state) => {
  const html = render(state);
  expect(html).toMatch(/标的图占位.*期权链占位/);
  expect(html).not.toContain("行情指引");
});
it("respects the allowed list and structure mode", () => {
  expect(render({ allowed: false })).not.toContain("行情指引");
  useTerminalStore.setState({ usChainView: "structure" });
  expect(render()).toContain("结构占位");
  expect(render()).not.toContain("行情指引");
});
