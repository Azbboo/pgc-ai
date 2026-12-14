import { describe, expect, it } from "vitest";
import type { AgentProposalItem, AdvisorPreferences } from "@/types/tradingAgent";
import type { ResearchPoolItem, UniversalKlineResponse } from "@/types/terminal";
import { hasPoolLevels, isPersonalObservation } from "@/lib/researchPoolLevels";
import { observedHistory } from "../observedHistory";
import { amount, checkEdits, fields, prose, stateOf } from "../proposalDisplay";
import { checkProfile, profileForm } from "../profileChanges";

const profile: AdvisorPreferences = {
  capital_tier: "MID",
  max_single_pos_pct: 0,
  auto_sync_enabled: false,
  sync_watchlist: true,
  sync_research_pool: false,
  sync_review_plan: false,
  watchlist_retention_days: 3,
};
const plan = {
  proposal_type: "BATTLE_PLAN_UPSERT",
  payload: { planned_pct: 2, stop_price: 8, strike_low: 9, strike_high: 10, target_price: 11 },
  risk_check: { single_pos_cap_pct: 3.25 },
  status: "PENDING",
  expires_at: "2026-12-04T12:00:00+00:00",
} as unknown as AgentProposalItem;

describe("个人授权与研究建议", () => {
  it("只在开通和接收范围变化时授权，零上限不会被默认值覆盖", () => {
    const original = profileForm(profile);
    expect(checkProfile(profile, original)).toMatchObject({
      error: "",
      permission: false,
      value: { max_single_pos_pct: 0 },
    });
    const on = { ...profile, auto_sync_enabled: true };
    expect(checkProfile(profile, profileForm(on)).permission).toBe(true);
    expect(checkProfile(on, { ...profileForm(on), watchlist_retention_days: 7 }).permission).toBe(true);
    expect(checkProfile(on, { ...profileForm(on), sync_review_plan: true }).permission).toBe(true);
    expect(checkProfile(on, { ...profileForm(on), max_single_pos_pct: "3.25" })).toMatchObject({
      permission: false,
      error: "",
    });
    expect(checkProfile(on, original)).toMatchObject({ permission: false, error: "" });
    expect(checkProfile(on, { ...profileForm(on), sync_watchlist: false }).error).toContain("至少");
    for (const value of ["", "-1", "3e2", "1.001", "51", "NaN"])
      expect(checkProfile(profile, { ...original, max_single_pos_pct: value }).error).toBeTruthy();
  });
  it("计划比例和防守价遵守上限及先后关系，不提交替换身份的字段", () => {
    const result = checkEdits(plan, { planned_pct: "3.25", strike_low: "9.35", symbol: "其他" });
    expect(result.patch).toEqual({ planned_pct: 3.25, strike_low: 9.35 });
    expect(checkEdits(plan, { planned_pct: "3.26" }).error).toContain("3.25%");
    expect(checkEdits(plan, { planned_pct: "0" }).error).toBeTruthy();
    expect(checkEdits(plan, { stop_price: "9.1" }).error).toContain("防守");
    expect(checkEdits(plan, { target_price: "10" }).error).toBeTruthy();
    expect(checkEdits(plan, { strike_low: "9.00" }).patch).toEqual({});
    expect(fields({ ...plan, proposal_type: "RISK_BOOK_PLAN" })[1].name).toBe("触发价");
  });
  it("不同提醒单位不可混用，过期即时生效", () => {
    const alert = {
      ...plan,
      proposal_type: "MONITOR_RULE_CREATE",
      payload: { rule_type: "PCT_SURGE", threshold: 3 },
    };
    expect(fields(alert)[0].unit).toBe("%");
    expect(fields({ ...alert, payload: { rule_type: "VOL_SPIKE" } })[0].unit).toBe("倍");
    expect(checkEdits(alert, { threshold: "2.35", rule_type: "PRICE_ABOVE" }).patch).toEqual({
      threshold: 2.35,
    });
    for (const value of ["", "0", "-1", "3e1", "1.234", "Infinity", "9999999"])
      expect(checkEdits(alert, { threshold: value }).error).toBeTruthy();
    const expiry = Date.parse("2026-12-04T20:00:00+08:00");
    expect(stateOf(plan, expiry - 1)).toBe("PENDING");
    expect(stateOf(plan, expiry)).toBe("EXPIRED");
    expect(stateOf({ ...plan, status: "REVERSED" }, expiry)).toBe("REVERSED");
    expect(amount(Infinity)).toBe("—");
    expect(prose({})).toBe("");
  });
  it("未保留的候选不加载到个人计划，也不在看盘图上画参考线", () => {
    const item = {
      ...plan.payload,
      ai_grade: "S",
      ai_summary: { price: 10 },
      plan_status: "WATCH",
    } as unknown as ResearchPoolItem;
    expect(hasPoolLevels(item)).toBe(true);
    for (const state of ["AI_PENDING", "AI_ARCHIVED"]) {
      const next = { ...item, plan_status: state };
      expect(isPersonalObservation(next)).toBe(false);
      expect(hasPoolLevels(next)).toBe(false);
    }
  });
  it("只用当时可见的同股日线，盘中不混入当天最高最低价", () => {
    const pick = { trade_date: "2026-12-03", symbol: "600410.SH", quant_facts: { price: 10 } };
    const series = {
      symbol: pick.symbol,
      period: "day",
      latest_trade_date: "2026-12-04",
      data_origin: "cached",
      is_closed_final: true,
      bars: [1, 2, 3, 4].map((i) => ({
        iso: "2026-12-0" + i,
        o: 10,
        h: i === 4 ? 100 : 11,
        l: 9,
        c: 10,
        prev: 10,
        turnoverYi: 3,
        hasTrades: true,
      })),
    } as UniversalKlineResponse;
    expect(observedHistory(pick, series)?.day.iso).toBe("2026-12-02");
    expect(observedHistory(pick, series, "SCHEDULED_POSTMARKET")).toMatchObject({
      day: { iso: "2026-12-03" },
      high: 11,
    });
    expect(
      observedHistory({ ...pick, quant_facts: { price: 12 } }, series, "SCHEDULED_POSTMARKET")?.day.iso
    ).toBe("2026-12-02");
    expect(observedHistory(pick, { ...series, symbol: "600519.SH" })).toBeNull();
    expect(observedHistory(pick, { ...series, adj_applied: true })).toBeNull();
    expect(observedHistory({ ...pick, trade_date: "2026-12-32" }, series)).toBeNull();
    series.bars[1].hasTrades = false;
    expect(observedHistory(pick, series)).toBeNull();
  });
});
