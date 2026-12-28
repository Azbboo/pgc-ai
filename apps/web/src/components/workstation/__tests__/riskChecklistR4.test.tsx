import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fundamentalsQueryKey, type StockFundamentalsResponse } from "@/lib/fundamentalsApi";
import { chartQuoteKey } from "@/lib/klineHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { StockRiskChecklistCard } from "../StockRiskChecklistCard";

const symbol = "600519.SH";
const day = "2026-12-18";

beforeEach(() => {
  vi.stubGlobal("React", React);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function renderCard(
  fundamentals: Partial<StockFundamentalsResponse>,
  quotes: Array<["intraday" | "day", string, number]> = []
) {
  const client = new QueryClient();
  const { klineRange, klineAdjustMode } = useTerminalStore.getInitialState();
  client.setQueryData(fundamentalsQueryKey(symbol), { symbol, trade_date: day, ...fundamentals });
  for (const [period, fetched_at, turnoverYi] of quotes) {
    client.setQueryData(chartQuoteKey(null, symbol, period, klineRange, klineAdjustMode), {
      symbol,
      period,
      latest_trade_date: day,
      fetched_at,
      quote: { turnoverYi, turnoverKnown: true },
    });
  }
  const markup = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <StockRiskChecklistCard symbol={symbol} stockName="贵州茅台" onAskDeepCheck={() => {}} />
    </QueryClientProvider>
  );
  client.clear();
  return markup;
}

describe("O2 R4 资金提示与同交易日成交额", () => {
  it("仅超大单 90 亿超出 8 亿成交额时，保留主力红柱且不误报融资或北向异常", () => {
    const html = renderCard({
      latest_turnover_yi: 8,
      latest_turnover_date: day,
      capital_flow_5d: {
        days: [{
          trade_date: day,
          main_net_yi: 1.2,
          super_large_net_yi: null,
          margin_net_buy_yi: 0.5,
          northbound_net_yi: 0.5,
          sanitized: true,
        }],
        main_net_5d_yi: 1.2,
        margin_net_5d_yi: 0.5,
        northbound_chg_5d: 0.5,
        sanitized_days: 1,
        trade_date_latest: day,
      },
    });
    expect(html).toContain("8.00亿");
    expect(html).toContain("已净化 1 日异常");
    expect(html).toContain('data-dir="pos"');
    expect(html).not.toContain("融资/北向异常");
    expect(html).toContain('title="2026-12-18 主力 +1.20亿（同日部分资金分项异常已净化）"');
  });

  it.each([
    ["2026-12-19T08:31:00+08:00", "2026-12-18T11:00:00+08:00", 6, 0.3, 6],
    ["2026-12-19T08:32:00+08:00", "2026-12-18T11:00:00+08:00", 0.3, 6, 0.3],
    ["2026-12-19 08:31", "2026-12-18 11:00", 6, 0.3, 6],
    ["2026-12-18T23:31:00Z", "2026-12-19T08:31:00+08:00", 0.3, 6, 6],
    ["2026-12-19T01:00:00Z", "2026-12-19T08:31:00+08:00", 0.3, 6, 0.3],
    ["2026-12-19T08:31:00.001+08:00", "2026-12-19T08:31:00.002+08:00", 6, 0.3, 0.3],
    ["09:31", "11:00", 6, 0.3, 0.3],
    ["2026-12-19 08:31:00", "11:00", 0.3, 6, 0.3],
  ] as const)("分时 %s 和日线 %s 按实际更新时间取值", (intraday, daily, first, second, latest) => {
    const html = renderCard(
      { latest_turnover_yi: 12, latest_turnover_date: "2026-12-17" },
      [["intraday", intraday, first], ["day", daily, second]]
    );
    expect(html).toContain(`data-risk-key="intraday_liquidity" data-risk-status="${latest === 6 ? "pass" : "danger"}"`);
    expect(html).toContain(`${latest.toFixed(2)}亿`);
  });
});
