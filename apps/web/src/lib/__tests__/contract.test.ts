import { describe, expect, it } from "vitest";
import {
  API_CONTRACT_PATHS,
  API_CONTRACT_VERSION,
  type ApiAgentConfigResponse,
  type ApiAuthTokenResponse,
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
    expect(API_CONTRACT_PATHS).not.toContain("/api/v1/stocks/pool");
    expect(API_CONTRACT_PATHS).not.toContain("/api/v1/overview/snapshot");
  });

  it("matches generated schema types for auth, watchlist, and agent config", () => {
    const authRes: ApiAuthTokenResponse = {
      access_token: "tok",
      token_type: "bearer",
      user: { user_id: "u1", username: "trader", display_name: "Trader", role: "trader" },
    };
    const wlRes: ApiWatchlistPayloadResponse = {
      groups: ["全部"],
      items: [
        { symbol: "600410.SH", code: "600410", name: "华胜天成", group_name: "主线核心", boards: 1 },
      ],
    };
    const cfgRes: ApiAgentConfigResponse = {
      llm_configured: false,
      base_url: "https://api.deepseek.com/v1",
      model: "deepseek-chat",
      engine_mode: "内置量化策略引擎",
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
    expect(healthSample.status).toBe("ok");
  });
});
