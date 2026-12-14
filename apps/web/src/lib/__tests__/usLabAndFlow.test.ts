import { describe, expect, it } from "vitest";
import type { ApiUsFlowEventItem, ApiUsLabSimulateResponse } from "@pgc-ai/api-contract";
import {
  buildPresetLegs,
  buildSimulateRequest,
  clampDteOffset,
  clampIvShiftPct,
  clampSpotShiftPct,
  computeDteFromExpiration,
  FLOW_TAG_LABELS,
  flowEventToLabDraft,
  isSimResultRenderable,
  mergeAndFilterFlowEvents,
  normalizeLabLegs,
  parseIntegerDteInput,
  parseSortOrderInput,
  sanitizeFiniteSeries,
  US_STRATEGY_PRESETS,
} from "../usLabHelpers";
import { US_OPTION_GLOSSARY } from "../usOptionsGlossary";
import {
  fmtSignedUsd,
  formatOccSymbol,
  isValidOccUnderlying,
  parseOccSymbol,
} from "../usOptionsHelpers";

const FORBIDDEN_PATTERN =
  /\b(duckdb|redis|jwt|api|json|websocket|polygon|massive|opra|alembic|sql|parquet|fastapi|pydantic|mtm|breakeven)\b|工程/i;

function makeFlow(overrides: Partial<ApiUsFlowEventItem> = {}): ApiUsFlowEventItem {
  return {
    event_id: "ev-1",
    ts: "2026-12-01T14:30:00Z",
    underlying: "NVDA",
    option_symbol: "O:NVDA261218C00150000",
    occ_symbol: "O:NVDA261218C00150000",
    option_type: "call",
    strike: 150,
    expiration: "2026-12-18",
    dte: 17,
    last_price: 4.5,
    bid: 4.4,
    ask: 4.6,
    size: 250,
    notional_usd: 112500,
    volume: 1200,
    open_interest: 400,
    vol_oi_ratio: 3.0,
    vol_gt_oi: true,
    iv: 0.48,
    side_sentiment: "BULLISH",
    aggressor: "BUY_ASK",
    flow_tag: "SWEEP",
    is_delayed: true,
    ...overrides,
  };
}

describe("OCC Symbol Formatting & Signed USD Guards", () => {
  it("formats and parses standard, fractional, and dot-ticker OCC symbols matching _OCC_RE", () => {
    const occ1 = formatOccSymbol("NVDA", "2026-12-18", "call", 150);
    expect(occ1).toBe("O:NVDA261218C00150000");
    expect(parseOccSymbol(occ1)).toEqual({
      underlying: "NVDA",
      expiration: "2026-12-18",
      optionType: "call",
      strike: 150,
    });

    const occ2 = formatOccSymbol("brk.b", "2027-01-15", "put", 425.5);
    expect(occ2).toBe("O:BRK.B270115P00425500");
    expect(parseOccSymbol(occ2)).toEqual({
      underlying: "BRK.B",
      expiration: "2027-01-15",
      optionType: "put",
      strike: 425.5,
    });

    expect(parseOccSymbol("INVALID")).toBeNull();
    expect(parseOccSymbol("O:NVDA261318C00150000")).toBeNull();
    // Reject impossible calendar dates (no silent rollover to March/May)
    expect(parseOccSymbol("O:NVDA260230C00150000")).toBeNull();
    expect(parseOccSymbol("O:NVDA260229C00150000")).toBeNull();
    expect(parseOccSymbol("O:NVDA260431P00150000")).toBeNull();
    expect(parseOccSymbol("O:NVDA280229C00150000")?.expiration).toBe("2028-02-29");

    // Reject invalid calendar dates & non-OCC tickers without silent corruption
    expect(formatOccSymbol("NVDA", "2026-02-30", "call", 150)).toBe("");
    expect(formatOccSymbol("NVDA", "2026-02-29", "call", 150)).toBe("");
    expect(formatOccSymbol("NVDA", "2026-04-31", "put", 150)).toBe("");
    expect(formatOccSymbol("C3AI", "2026-12-18", "call", 30)).toBe("");
    expect(formatOccSymbol("BRK-B", "2027-01-15", "put", 425.5)).toBe("O:BRK.B270115P00425500");
    expect(isValidOccUnderlying("BRK-B")).toBe(true);
    expect(isValidOccUnderlying("C3AI")).toBe(false);

    expect(computeDteFromExpiration("2026-02-30")).toBe(0);
    expect(computeDteFromExpiration("2026-02-29")).toBe(0);
    expect(computeDteFromExpiration("2026-04-31")).toBe(0);
  });

  it("formats signed USD safely with zero NaN/Infinity leaks", () => {
    expect(fmtSignedUsd(125.4)).toBe("+$125.40");
    expect(fmtSignedUsd(-42.5)).toBe("-$42.50");
    expect(fmtSignedUsd(0)).toBe("$0.00");
    expect(fmtSignedUsd(Number.NaN)).toBe("--");
    expect(fmtSignedUsd(Infinity)).toBe("--");
    expect(fmtSignedUsd(null)).toBe("--");
  });
});

describe("Unusual Flow Merge & Multi-Dimensional Client Filtering", () => {
  it("deduplicates WS + REST by event_id (preferring WS) and applies all filters including flowTag", () => {
    const ws = [
      makeFlow({ event_id: "ev-1", flow_tag: "SWEEP", notional_usd: 200000, dte: 5, vol_gt_oi: true }),
      makeFlow({ event_id: "ev-2", underlying: "SPY", option_type: "put", side_sentiment: "BEARISH", flow_tag: "BLOCK", notional_usd: 600000, dte: 0, vol_gt_oi: false }),
    ];
    const rest = [
      makeFlow({ event_id: "ev-1", notional_usd: 99999 }),
      makeFlow({ event_id: "ev-3", underlying: "NVDA", flow_tag: "UNUSUAL_VOL", notional_usd: 45000, dte: 12, vol_gt_oi: true }),
    ];

    const all = mergeAndFilterFlowEvents(ws, rest, {
      underlying: "ALL",
      minPremium: 0,
      sentiment: "ALL",
      minDte: null,
      maxDte: null,
      volGtOiOnly: false,
      flowTag: "ALL",
    });
    expect(all.map((e) => e.event_id)).toEqual(["ev-1", "ev-2", "ev-3"]);
    expect(all[0].notional_usd).toBe(200000);

    const sweepOnly = mergeAndFilterFlowEvents(ws, rest, {
      underlying: "NVDA",
      minPremium: 100_000,
      sentiment: "BULLISH",
      minDte: 1,
      maxDte: 10,
      volGtOiOnly: true,
      flowTag: "SWEEP",
    });
    expect(sweepOnly.map((e) => e.event_id)).toEqual(["ev-1"]);

    const zeroDteBlock = mergeAndFilterFlowEvents(ws, rest, {
      underlying: "SPY",
      minPremium: 500_000,
      sentiment: "BEARISH",
      minDte: 0,
      maxDte: 0,
      volGtOiOnly: false,
      flowTag: "BLOCK",
    });
    expect(zeroDteBlock.map((e) => e.event_id)).toEqual(["ev-2"]);

    // Integer DTE normalization prevents fractional values from triggering backend 422
    expect(parseIntegerDteInput("1.5")).toBe(1);
    expect(parseIntegerDteInput("-3")).toBe(0);
    expect(parseIntegerDteInput("  ")).toBeNull();
    expect(parseIntegerDteInput("7")).toBe(7);

    const fractionalDte = mergeAndFilterFlowEvents(ws, rest, {
      underlying: "ALL",
      minPremium: 0,
      sentiment: "ALL",
      minDte: 1.5,
      maxDte: 5.9,
      volGtOiOnly: false,
      flowTag: "ALL",
    });
    expect(fractionalDte.map((e) => e.event_id)).toEqual(["ev-1"]);
  });

  it("converts flow event to Lab draft preserving SELL_BID side and valid OCC code", () => {
    const draft = flowEventToLabDraft(makeFlow({ aggressor: "SELL_BID", strike: 155 }));
    expect(draft.underlying).toBe("NVDA");
    expect(draft.legs).toHaveLength(1);
    expect(draft.legs[0].side).toBe("SELL");
    expect(draft.legs[0].occ_symbol).toBe("O:NVDA261218C00150000");
  });
});

describe("Payoff Lab Presets, Normalization, Clamping & Terminology Hygiene", () => {
  it("builds valid multi-leg presets and auto-synthesizes OCC symbols for custom legs", () => {
    const condor = buildPresetLegs("IRON_CONDOR", "SPY", 600, "2026-12-18");
    expect(condor).toHaveLength(4);
    expect(condor.every((l) => /^O:SPY261218[CP]\d{8}$/.test(l.occ_symbol))).toBe(true);

    const spread = buildPresetLegs("VERTICAL_SPREAD", "NVDA", 140, "2026-12-18");
    expect(spread.map((l) => l.side)).toEqual(["BUY", "SELL"]);

    const normalized = normalizeLabLegs(
      [{ strike: 145, option_type: "put", side: "SELL", expiration: "2026-12-18" }],
      "NVDA",
      "2026-12-18"
    );
    expect(normalized[0].occ_symbol).toBe("O:NVDA261218P00145000");
    expect(normalized[0].contracts).toBe(1);
    expect(normalized[0]).toMatchObject({ assumed: true, entry_price: 0, iv: 0 });
  });

  it("clamps scenario sliders and sanitizes NaN/Infinity in simulate payloads and series", () => {
    expect(clampSpotShiftPct(99)).toBe(30);
    expect(clampSpotShiftPct(Number.NaN)).toBe(0);
    expect(clampIvShiftPct(-120)).toBe(-50);
    expect(clampDteOffset(45, 20)).toBe(20);
    expect(clampDteOffset(20, 5)).toBe(5);
    expect(clampDteOffset(-5, 20)).toBe(0);

    // Admin sort_order=0 must be preserved (never coerced to 100)
    expect(parseSortOrderInput("0")).toBe(0);
    expect(parseSortOrderInput(" 0 ")).toBe(0);
    expect(parseSortOrderInput("")).toBe(100);
    expect(parseSortOrderInput("-5")).toBe(0);
    expect(parseSortOrderInput("12000")).toBe(9999);

    const legs = buildPresetLegs("STRADDLE", "NVDA", 130, "2026-12-18").map(l => ({ ...l, entry_price: 2, iv: 0.35 }));
    const req = buildSimulateRequest("nvda", 130, Number.NaN, 15, 5, legs);
    expect(req.underlying).toBe("NVDA");
    expect(req.spot_price).toBe(130);
    expect(req.iv_shift).toBe(0.15);
    expect(req.legs).toHaveLength(2);

    expect(sanitizeFiniteSeries([1, Number.NaN, Infinity, -5])).toEqual([1, 0, 0, -5]);

    const sim: ApiUsLabSimulateResponse = {
      underlying: "NVDA",
      spot_price: 130,
      spot_grid: [120, 130, 140],
      expiration_payoff: [0, 0, 10],
      expiration_pnl: [-200, -200, 800],
      t_plus_n_payoff: [1, 2, 10],
      tn_pnl: [-100, 0, 800],
      breakevens: [132],
      grid_max_loss: -200,
      grid_max_profit: 800,
      max_loss: -200,
      max_profit: null,
      net_entry_cost: 200,
      aggregate_greeks: { net_delta: 0.5, net_gamma: 0.02, net_theta: -12, net_vega: 18 },
    };
    expect(isSimResultRenderable(sim)).toBe(true);
    expect(isSimResultRenderable(null)).toBe(false);
  });

  it("contains zero forbidden technical/vendor terms in glossary and M5 labels", () => {
    for (const label of Object.values(FLOW_TAG_LABELS)) {
      expect(FORBIDDEN_PATTERN.test(label)).toBe(false);
    }
    for (const preset of US_STRATEGY_PRESETS) {
      expect(FORBIDDEN_PATTERN.test(preset.label)).toBe(false);
    }
    for (const entry of Object.values(US_OPTION_GLOSSARY)) {
      expect(FORBIDDEN_PATTERN.test(entry.cnTitle)).toBe(false);
      expect(FORBIDDEN_PATTERN.test(entry.summary)).toBe(false);
    }
  });
});
