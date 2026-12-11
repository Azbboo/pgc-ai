import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { reviewApi } from "../reviewApi";

const FORBIDDEN_DEV_JARGON = [
  /\bDuckDB\b/i,
  /\bRedis\b/i,
  /\bPostgreSQL\b/i,
  /\bFastAPI\b/i,
  /\bWebSocket\b/i,
  /\bMeoZ\b/i,
  /\bTavily\b/i,
  /\bBocha\b/i,
  /\bOPRA\b/i,
  /\bPolygon\b/i,
  /\bMassive\b/i,
  /\bARB_0[1-5]\b/,
  /\bLayer-1\b/i,
];

const FILES_TO_CHECK = [
  "../../components/deduction/HotmoneyHoldingsPanel.tsx",
  "../../components/deduction/ReviewOverviewFlow.tsx",
  "../../components/deduction/ReviewSimpleEmotionChart.tsx",
  "../../components/deduction/DeductionWorkspace.tsx",
  "../../components/workstation/StockIntelTab.tsx",
  "../../components/modals/SeatDossierModal.tsx",
];

describe("Hot-money holdings endpoints, minimalist /review redesign & jargon compliance", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("calls the four review holdings endpoints with expected query parameters", async () => {
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(
        new Response(JSON.stringify({ items: [], total: 0, positions: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      )
    );
    vi.stubGlobal("fetch", fetchMock);

    await reviewApi.stockHoldingsRanking({
      days: 20,
      scope: "hotmoney_inst",
      mode: "calibrated",
      includeSuspectedExit: true,
      search: "东财",
      limit: 30,
    });
    await reviewApi.traderHoldingsRanking({
      days: 10,
      scope: "hotmoney",
      mode: "raw_net",
      includeSuspectedExit: false,
    });
    await reviewApi.singleStockHoldings("300059.SZ", 20, "all_active", "calibrated");
    await reviewApi.singleTraderHoldings("陈小群", 30, "calibrated", true);

    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain(
      "/review/holdings/stocks?days=20&scope=hotmoney_inst&mode=calibrated&include_suspected_exit=true"
    );
    expect(String(fetchMock.mock.calls[1]?.[0])).toContain(
      "/review/holdings/traders?days=10&scope=hotmoney&mode=raw_net&include_suspected_exit=false"
    );
    expect(String(fetchMock.mock.calls[2]?.[0])).toContain(
      "/review/holdings/stock/300059.SZ?days=20&scope=all_active&mode=calibrated"
    );
    expect(String(fetchMock.mock.calls[3]?.[0])).toContain("/review/holdings/trader?trader=");
  });

  it("keeps redesigned /review & holdings UI free of dev/vendor jargon and removes ReviewNavRail clutter", () => {
    for (const rel of FILES_TO_CHECK) {
      const fullPath = path.resolve(__dirname, rel);
      const src = fs.readFileSync(fullPath, "utf-8");
      for (const pat of FORBIDDEN_DEV_JARGON) {
        expect(pat.test(src), `Forbidden term ${pat} found in ${rel}`).toBe(false);
      }
    }

    const wsSrc = fs.readFileSync(
      path.resolve(__dirname, "../../components/deduction/DeductionWorkspace.tsx"),
      "utf-8"
    );
    expect(wsSrc).toContain("UnderlineTabs");
    expect(wsSrc).toContain("ReviewOverviewFlow");
    expect(wsSrc).toContain("HotmoneyHoldingsPanel");
    expect(wsSrc).not.toContain("ReviewCockpitDrawer");
    expect(wsSrc).not.toContain("DiffusionMapPanel");
    expect(wsSrc).not.toContain("HotmoneyFlowMapPanel");
    expect(wsSrc).not.toContain("ReviewNavRail");

    const holdingsSrc = fs.readFileSync(
      path.resolve(__dirname, "../../components/deduction/HotmoneyHoldingsPanel.tsx"),
      "utf-8"
    );
    expect(holdingsSrc).not.toContain("<select");
  });
});
