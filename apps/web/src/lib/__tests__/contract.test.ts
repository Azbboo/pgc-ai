import { describe, expect, expectTypeOf, it } from "vitest";
import type { jobs } from "@/components/research/tasks/model";
import type { library } from "@/components/research/library/client";
import type { lab } from "@/components/screener/studyModel";
import type { Journal } from "@/components/trade/journal";
import type { Capital, Summary } from "@/components/trade/capital";
import type { Repricing } from "@/components/us/personalExecution";
import type { InboxItem, Policy } from "@/components/alerts/memberAlerts";
import type { Check } from "@/components/admin/quality/model";
import {
  type ApiAssessmentReport,
  API_CONTRACT_PATHS,
  API_CONTRACT_VERSION,
  type ApiAgentConfigResponse,
  type ApiAuthTokenResponse,
  type ApiOptionStrategyDraft,
  type ApiUsPositionsListResponse,
  type ApiWatchlistPayloadResponse,
  type paths,
} from "@pgc-ai/api-contract";

describe("@pgc-ai/api-contract generated types & manifest", () => {
  it("exports version 7.0.0 and core v1 endpoints without legacy v1/v2 dead paths", () => {
    expect(API_CONTRACT_VERSION).toBe("7.0.0");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/health");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/auth/login");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/strategy/arena");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/review/hotmoney-panoramic");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/us/universe");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/us/quotes/{symbol}");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/us/options/{underlying}/chain");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/us/options/{underlying}/structure");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/us/flow");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/us/lab/simulate");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/us/positions");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/us/monitor/rules");
    expect(API_CONTRACT_PATHS).toContain("/api/v1/us/copilot/strategy-draft");
    expect(API_CONTRACT_PATHS).not.toContain("/api/v1/stocks/pool");
    expect(API_CONTRACT_PATHS).not.toContain("/api/v1/overview/snapshot");
  });

  it("matches generated schema types for auth, watchlist, agent config, and US options", () => {
    const authRes: ApiAuthTokenResponse = {
      access_token: "tok",
      token_type: "bearer",
      user: { user_id: "u1", username: "trader", display_name: "Trader", role: "trader" },
    };
    const wlRes: ApiWatchlistPayloadResponse = {
      groups: ["全部"],
      items: [{ symbol: "600410.SH", code: "600410", name: "华胜天成", group_name: "主线核心", boards: 1 }],
    };
    const cfgRes: ApiAgentConfigResponse = {
      llm_configured: false,
      base_url: "https://api.deepseek.com/v1",
      model: "deepseek-chat",
      engine_mode: "内置量化策略引擎",
    };
    const usPosRes: ApiUsPositionsListResponse = {
      positions: [],
      portfolio_greeks: {
        net_delta: 0,
        net_gamma: 0,
        net_theta: 0,
        net_vega: 0,
        total_unrealized_pnl: 0,
      },
    };
    const draftSample: ApiOptionStrategyDraft = {
      draft_id: "d1",
      underlying: "NVDA",
      underlying_symbol: "NVDA",
      spot_price: 145,
      strategy_name: "牛市看涨价差",
      strategy_type: "BULL_CALL_SPREAD",
      market_view: "温和看涨",
      rationale: "GEX 支撑良好",
      legs: [
        {
          occ_symbol: "O:NVDA261218C00145000",
          option_symbol: "O:NVDA261218C00145000",
          underlying: "NVDA",
          option_type: "call",
          side: "BUY",
          strike: 145,
          expiration: "2026-12-18",
          dte: 17,
          quantity: 1,
          contracts: 1,
          entry_price: 5.42,
          ref_price: 5.42,
          iv: 0.44,
        },
      ],
    };
    type HealthResp = paths["/api/v1/health"]["get"]["response"];
    const healthSample: HealthResp = {
      status: "ok",
      window_mode: "rolling_20_trading_days",
      latest_trade_date: "2026-11-27",
      trading_days_count: 20,
      meoz_configured: false,
      data_source: "seed_fallback",
    };
    expect(authRes.user.role).toBe("trader");
    expect(wlRes.items[0].symbol).toBe("600410.SH");
    expect(cfgRes.llm_configured).toBe(false);
    expect(usPosRes.portfolio_greeks.net_delta).toBe(0);
    expect(draftSample.legs[0].occ_symbol).toBe("O:NVDA261218C00145000");
    expect(healthSample.status).toBe("ok");
  });
});

describe("workspace response contracts", () => {
  it("keeps research and strategy clients assignable to their endpoint responses", () => {
    type Payload<F extends (...args: never[]) => unknown> = Awaited<ReturnType<F>>;
    expectTypeOf<Payload<typeof jobs.list>>().toMatchTypeOf<
      paths["/api/v1/user/research/jobs"]["get"]["response"]
    >();
    expectTypeOf<Payload<typeof jobs.detail>>().toMatchTypeOf<
      paths["/api/v1/user/research/jobs/{key}"]["get"]["response"]
    >();
    expectTypeOf<Payload<typeof jobs.estimate>>().toMatchTypeOf<
      paths["/api/v1/user/research/jobs/estimate"]["post"]["response"]
    >();
    expectTypeOf<Payload<typeof jobs.report>>().toMatchTypeOf<
      paths["/api/v1/user/research/jobs/{key}/reports"]["get"]["response"]
    >();
    expectTypeOf<Payload<typeof library.open>>().toMatchTypeOf<
      paths["/api/v1/user/research/materials/{key}"]["get"]["response"]
    >();
    expectTypeOf<Payload<typeof library.memory>>().toMatchTypeOf<
      paths["/api/v1/user/research/memory"]["get"]["response"]
    >();
    expectTypeOf<Payload<typeof library.viewMethod>>().toMatchTypeOf<
      paths["/api/v1/user/research/methods/{key}"]["get"]["response"]
    >();
    expectTypeOf<Payload<typeof lab.run>>().toMatchTypeOf<
      paths["/api/v1/strategy/lab/run"]["post"]["response"]
    >();
    expectTypeOf<Payload<typeof lab.preference>>().toEqualTypeOf<
      paths["/api/v1/strategy/lab/ranking"]["get"]["response"]
    >();
  });

  it("checks ledger, alert and admin projections against the generated paths", () => {
    type Trades = paths["/api/v1/user/trades"]["get"]["response"];
    type Totals = "revision" | "cost" | "as_of" | "unrealized" | "realized" | "fees_missing";
    expectTypeOf<Pick<Journal, Totals>>().toEqualTypeOf<Pick<Trades, Totals>>();
    expectTypeOf<Capital>().toMatchTypeOf<paths["/api/v1/user/capital"]["get"]["response"]>();
    expectTypeOf<Summary>().toMatchTypeOf<paths["/api/v1/user/capital/summary"]["get"]["response"]>();
    type Leg = paths["/api/v1/user/us-trades"]["get"]["response"]["groups"][number]["legs"][number];
    expectTypeOf<Repricing>().toEqualTypeOf<Leg["exits"][number]["pnl"]>();
    type Inbox = paths["/api/v1/monitor/inbox"]["get"]["response"];
    expectTypeOf<InboxItem>().toMatchTypeOf<NonNullable<Inbox["items"]>[number]>();
    expectTypeOf<Policy>().toMatchTypeOf<Inbox["policy"]>();
    expectTypeOf<Check>().toEqualTypeOf<
      paths["/api/v1/admin/quality/runs/{run_id}"]["get"]["response"]["checks"][number]
    >();
    expectTypeOf<ApiAssessmentReport>().toEqualTypeOf<
      paths["/api/v1/admin/research/evaluations/{run_id}"]["get"]["response"]
    >();
  });
});
