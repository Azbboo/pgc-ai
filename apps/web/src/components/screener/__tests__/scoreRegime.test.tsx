import React from "react";
import { renderToStaticMarkup as render } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { BudgetReading, PortfolioStrip, ScoreBadge } from "../RiskReadings";

vi.mock("@/components/shared/InfoTip", () => ({
  InfoTip: ({ content, label }: { content: string; label: string }) => <button aria-label={label}>{content}</button>,
}));

beforeEach(() => vi.stubGlobal("React", React));
afterEach(() => vi.unstubAllGlobals());

const forbidden = /OOS|\bIS\b|ATR|LHB|S56|DuckDB|\bIC\b|Sharpe|Regime|NaN|undefined|Infinity|\[object Object\]/;

it.each(["S", "A", "B"] as const)("评级和降档原因 %s", (grade) => {
  const score = grade === "B" ? 61 : 92;
  const factors = {
    percentile_score: score, s_veto_reason: grade === "A" ? "波动偏高降档" : null,
    factor_breakdown: {
      low_atr_14: { score: 76 }, dna_score: { score: 63 }, raw_score: { score: 70 },
      mf_pct_board: { score: 85 }, etf_inflow_3d5d: { score: 50, missing: true },
      lhb_real: { score: 50, missing: true }, s56_us: { score: 75 },
    },
  };
  const html = render(<ScoreBadge grade={grade} score={score} factors={factors} className="" />);
  expect(html).toContain(grade + "级");
  expect(html).toMatch(/title=".*百分位分/);
  if (grade !== "B") expect(html).toContain("同策略前 10%");
  if (grade === "A") expect(html).toContain("波动偏高降档");
  expect(html).toContain("行业资金 50（缺数按中性）");
  expect(html).toContain("波动稳健 76");
  expect(html).toContain("同策略按相同时点比较，前25个交易日占六成，当日占四成。当日不足四只时只看前者。");
  expect(html).not.toMatch(forbidden);
});

it("按总仓折算单轨上限并呈现影子摘要", () => {
  const html = render(<>
    <BudgetReading selection="vol_breakout" regime={{
      gross_cap: .35, regime_label: "弱势防御轮动", track_weights: { short_term: .2, defensive: .55 },
      strategy_tracks: { vol_breakout: "short_term" },
    }} />
    <PortfolioStrip active={{ strategy_ids: ["a", "b", "c", "d"], total_return_pct: 2, breaker_active: true, breaker_days: 3, sharpe: .75 }}
      shadow={{ strategy_ids: ["a", "b", "c", "d", "e", "f"], total_return_pct: -1.1 }} />
  </>);
  expect(html).toMatch(/弱势防御轮动.*35%.*短线.*7%/);
  expect(html).toMatch(/主战全局风控组合（4 套）.*另加 2 套观察策略.*半仓熔断.*影子观察（6 套）/);
  expect(html).not.toMatch(forbidden);
});

it("旧记录不虚构分位与仓位", () => {
  expect(render(<BudgetReading selection="opportunities" />)).toBe("");
  expect(render(<PortfolioStrip />)).toBe("");
  const old = render(<ScoreBadge grade="A" score={80} className="" factors={{}} />);
  expect(old).not.toMatch(/百分位|同策略前|缺数/);
  expect(old).toContain("80分");
});
