import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { currentQuoteFields, layoutPreferences, type LayoutPreferences } from "@/stores/layoutPreferences";
import { type TerminalStore, useTerminalStore } from "@/stores/useTerminalStore";
import { QuoteHeader, QuoteRow, QuoteScroll, quoteScrollDelta } from "../QuoteList";

// Render each case with the hydrated preference snapshot, even in the Node renderer.
vi.mock("@/stores/useTerminalStore", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/stores/useTerminalStore")>();
  const store = original.useTerminalStore;
  return {
    ...original,
    useTerminalStore: Object.assign(
      (select: (s: TerminalStore) => unknown) => select(store.getState()),
      store
    ),
  };
});

beforeEach(() => {
  vi.stubGlobal("React", React);
});
afterEach(() => {
  useTerminalStore.setState(useTerminalStore.getInitialState());
  vi.unstubAllGlobals();
});

function renderQuotes(symbol = "000001.SZ") {
  return renderToStaticMarkup(
    <>
      <QuoteHeader order={null} onOrder={() => {}} leading={[["strength", "竞价强度"]]} trends />
      <QuoteScroll symbols={[symbol]}>
        <QuoteRow symbol={symbol} name="测试" price={11.73} change={2.81} onSelect={() => {}}>
          第二行
        </QuoteRow>
      </QuoteScroll>
    </>
  );
}

describe("行情列偏好", () => {
  it("关闭走势时不挂载行情查询，表头与数值一起换序", () => {
    useTerminalStore.setState({
      quoteColumns: { watchlist: { trends: false, details: false, changeFirst: true } },
    });
    // No QueryClientProvider here: mounting the price query would throw.
    const html = renderQuotes();
    expect(html).not.toContain("近20日");
    expect(html).not.toContain("第二行");
    expect(html).toMatch(/涨跌幅.*现价.*\+2\.81%.*11\.73/);
  });

  it("各场景相互独立，缺少走势数据仍占住该列", () => {
    useTerminalStore.setState({
      leftTab: "plan",
      quoteColumns: { watchlist: { trends: false, changeFirst: true } },
    });
    const html = renderQuotes("缺代码");
    expect(html).toMatch(/近20日.*现价.*涨跌幅.*—.*11\.73.*\+2\.81%.*第二行/);
  });

  it("保存本机和布局快照，兼容未记录列的旧布局", () => {
    const quoteColumns = { strong: { changeFirst: true, details: true } };
    useTerminalStore.setState({ leftTab: "strong", quoteColumns });
    const state = useTerminalStore.getState();
    const saved = layoutPreferences(state);
    expect(useTerminalStore.persist.getOptions().partialize?.(state)).toMatchObject({ quoteColumns });
    expect(saved.quoteColumns).toEqual(quoteColumns);
    const old: LayoutPreferences = { ...saved };
    delete old.quoteColumns;
    useTerminalStore.setState(old);
    expect(currentQuoteFields(useTerminalStore.getState())).toEqual(quoteColumns.strong);
    useTerminalStore.setState({ quoteColumns: {} });
    useTerminalStore.setState(saved);
    expect(currentQuoteFields(useTerminalStore.getState())).toEqual(quoteColumns.strong);
  });

  it("仅滚过超出可见区域的距离，完整可见时不滚动", () => {
    const view = { top: 150, bottom: 450 };
    expect(quoteScrollDelta(view, { top: 148, bottom: 190 })).toBe(-2);
    expect(quoteScrollDelta(view, { top: 430, bottom: 480 })).toBe(30);
    expect(quoteScrollDelta(view, { top: 150, bottom: 198 })).toBe(0);
    expect(quoteScrollDelta(view, { top: 410, bottom: 450 })).toBe(0);
  });
});
