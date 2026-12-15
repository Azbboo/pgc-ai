import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { API_CONTRACT_PATHS } from "@pgc-ai/api-contract";
import { useAuthStore } from "@/stores/useAuthStore";
import { api } from "@/lib/api";

const WEB_SRC = path.resolve(__dirname, "../../..");

function readSrc(relPath: string): string {
  return fs.readFileSync(path.join(WEB_SRC, relPath), "utf-8");
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  useAuthStore.getState().clearAuth();
});

describe("R2 Research Pool V3 buy-point & defense lifecycle UI/contract", () => {
  it("exposes /api/v1/research-pool/{pool_id}/transition in generated OpenAPI contract", () => {
    expect(API_CONTRACT_PATHS).toContain("/api/v1/research-pool/{pool_id}/transition");
  });

  it("uses 100% pure-Chinese trader terms in ResearchPoolSidebar with zero dev/English jargon", () => {
    const src = ["ResearchPoolSidebar", "PlanPoolCard", "PoolCardSummary"]
      .map((name) => readSrc("components/screener/" + name + ".tsx")).join("\n");
    for (const expected of [
      "待买预案",
      "分批止盈",
      "结构防守",
      "入场价",
      "观察条件符合",
      "check.detail",
      "记成交",
      "观察淘汰",
      "标记了结",
      "重新观察",
      "看已了结/淘汰",
    ]) {
      expect(src).toContain(expected);
    }

    for (const forbidden of [
      "TP1",
      "V3",
      "MAE",
      "AI待审",
      "AI 评级",
      "AI 分级",
      "DuckDB",
      "Redis",
      "VWAP",
      "SOP",
    ]) {
      expect(src).not.toContain(forbidden);
    }
  });

  it("calls POST /api/v1/research-pool/{pool_id}/transition with bearer token and payload", async () => {
    const mockFetch = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify([
          {
            pool_id: "pool-1",
            symbol: "600410.SH",
            lifecycle_stage: "HOLDING",
            lifecycle_label: "持仓防守中",
            tp1_price: 11.0,
            trailing_stop: 9.6,
          },
        ]),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );
    vi.stubGlobal("fetch", mockFetch);

    useAuthStore
      .getState()
      .setAuth({ user_id: "member", display_name: "甲", username: "one", role: "trader" }, "tok-test");
    const res = await api.transitionResearchPool("tok-test", "pool-1", {
      action: "CONFIRM_ENTRY",
      entry_price: 10.0,
      mount_defense_alert: true,
    });

    expect(res).toHaveLength(1);
    expect(res[0]?.lifecycle_stage).toBe("HOLDING");
    expect(mockFetch).toHaveBeenCalledTimes(1);
    const [url, init] = mockFetch.mock.calls[0] as [string, RequestInit];
    expect(url).toContain("/api/v1/research-pool/pool-1/transition");
    expect(init.method).toBe("POST");
    const authHeader =
      init.headers instanceof Headers
        ? init.headers.get("Authorization")
        : (init.headers as Record<string, string>)["Authorization"];
    expect(authHeader).toBe("Bearer tok-test");
    expect(JSON.parse(String(init.body))).toEqual({
      action: "CONFIRM_ENTRY",
      entry_price: 10.0,
      mount_defense_alert: true,
    });
  });
});
