import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readTheme, sectorTarget, stripSectorPrefix } from "@/components/theme/discoveryRoute";
import { ReadingPosition } from "@/stores/readingPosition";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { RollingDayPulse, SafetySpaceStockRow } from "@/types/terminal";
import { SafetySpaceMatrix } from "../SafetySpaceMatrix";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("react", async (load) => ({
  ...await load<typeof import("react")>(),
  useSyncExternalStore: (_subscribe: unknown, read: () => unknown) => read(),
}));

const day = "2026-12-11";
const stock = {
  symbol: "600410.SH", code: "600410", name: "样本甲", boards: 3, close: 10, pct_chg: 10,
  board_label: "主板 10%", ord_3d_threshold_pct: 20, dev_2d_pct: 18, ord_t1_trigger_pct: 1.7,
  ord_t1_trigger_price: 10.17, ord_triggers_on_limit_up: true, severe_triggers_on_limit_up: true,
  urgency_level: "CRITICAL_SEVERE", urgency_reason: "接近十日红线", dev_10d_pct: 98, dev_30d_pct: 145,
  t1_safe_cap_price: 10.2, t1_max_safe_pct: 2, t1_trigger_price: 10.21, cum_10d_pct: 12,
  days: Array.from({ length: 10 }, (_, i) => ({
    day_idx: i + 1, label: "T+" + (i + 1), mmdd: "12-" + (14 + i), pct_chg: 1,
    window_released: i === 2, status: "PARTIAL", safe_cap_price: 10.2, trigger_price: 10.21, trigger_pct: 2.1,
  })),
} as SafetySpaceStockRow;

let client: QueryClient;
const preview = vi.fn();

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  useTerminalStore.setState({
    ...useTerminalStore.getInitialState(), activeView: "echelon", dayIdx: 0, places: new ReadingPosition(),
    rollingDays: [{ iso: day } as RollingDayPulse], openQuickView: preview, echelonMode: "SAFETY",
  });
  client = new QueryClient();
});
afterEach(() => {
  client.clear();
  vi.restoreAllMocks();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

function render(patch: Partial<SafetySpaceStockRow> = {}, latest = true) {
  const params = {
    trade_date: day, pool: "all_danger", sort_by: "danger_first", filter_mode: "all",
    mode: "EXACT", assumed_index_pct: 0, extra_symbols: "", limit: 30,
  };
  client.setQueryData(["safety-space", useAuthStore.getState().authUser?.user_id, useAuthStore.getState().generation, params], {
    trade_date: day, rows: [{ ...stock, ...patch }], is_latest_close: latest,
    summary: { total_count: 4, severe_tomorrow_count: 1, ord_3d_imminent_count: 2, near_redline_count: 3 },
  });
  const spy = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}><SafetySpaceMatrix tradeDate={day} /></QueryClientProvider>
  );
  const calls = spy.mock.calls.slice();
  spy.mockRestore();
  expect(html).not.toMatch(/<select|NaN|Infinity|undefined|\[object Object\]/);
  function click(tag: string, text?: string) {
    const target = calls.find(([type, props, ...children]) => type === tag &&
      (text ? children.includes(text) : !!(props as { onClick?: unknown })?.onClick));
    if (!target) throw Error("未找到 " + (text ?? tag));
    (target[1] as { onClick: (event: { stopPropagation: () => void }) => void }).onClick({ stopPropagation: vi.fn() });
  }
  return { html, click };
}

describe("全市场异动预警", () => {
  it("默认按最易触线排序，显示四个带计数的筛选与两道红线", () => {
    const { html } = render();
    expect(html).toMatch(/aria-selected="true"[^>]*>.*?全市场高危预警.*连板高标池.*10%涨停池/);
    expect(html).toMatch(/aria-pressed="true">最易异动优先/);
    expect(html).toMatch(/全部高危 <b>4.*明日即触严重异动 <b>1.*临近3日异动 <b>2.*压线控异动 <b>3/);
    expect(html).toMatch(/高危预警榜.*10日全景矩阵.*3日常规异动.*10日\/30日严重异动/);
    expect(html).toMatch(/明日触严重异动.*接近十日红线.*近2日偏离.*width:90%.*明日 \+1.70% \(¥10.17\) 触发/);
    expect(html).toContain("涨停即触 · 压线 ≤+2.00% (¥10.20)");
    expect(html).toMatch(/看图.*>推演<.*10日沙盘/);
  });

  it("点击整行展开十日色块和可调整沙盘，历史看图携带截止日", () => {
    const { html, click } = render({}, false);
    expect(html).not.toContain(">推演</button>");
    expect(html).not.toContain("未来十日安全空间");
    click("button", "看图");
    expect(preview).toHaveBeenCalledWith(stock.symbol, expect.objectContaining({ day }));
    click("tr");
    const opened = render({}, false);
    expect(opened.html.match(/data-status="PARTIAL"/g)).toHaveLength(10);
    expect(opened.html).toMatch(/旧低价滚出窗口[\s\S]*T\+10累计可涨[\s\S]*调整前五日涨跌幅/);
    expect(opened.html.match(/type="range"/g)).toHaveLength(5);
    opened.click("button", "10日沙盘 ");
    expect(render().html).not.toContain("未来十日安全空间");
  });

  it("接近红线不等同于涨停即触，缺字段不误报安全", () => {
    const partial = { severe_triggers_on_limit_up: false, room_to_trigger_pct: 8 };
    expect(render(partial).html).toMatch(/临近严重异动.*距红线余 \+8.0%/);
    const { html } = render({ ...partial, urgency_level: undefined, ord_3d_threshold_pct: 0,
      dev_2d_pct: undefined, ord_t1_trigger_price: undefined });
    expect(html).toMatch(/异动待核.*明日触发价待核/);
    expect(html).not.toContain("涨停即触");
  });

  it("板块链接、选中项与列表代码均兼容渠道前缀", () => {
    expect(stripSectorPrefix("KPL:801519k")).toBe("801519k");
    expect(stripSectorPrefix(" kPl:801519k ")).toBe("801519k");
    const target = readTheme(new URLSearchParams("sector=KPL%3A801519k"));
    expect(target.selectedCode).toBe("801519k");
    const row = { sector_code: "KPL:801519k", sector_name: "样本板块" };
    expect(sectorTarget([row], target.selectedCode, false)).toBe(row);
    expect(sectorTarget([{ ...row, sector_code: "801519k" }], "kpl:801519k", false)).toBeDefined();
    expect(sectorTarget([row], "801519", true)).toBeUndefined();
  });
});
