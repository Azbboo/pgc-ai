import { describe, expect, it } from "vitest";
import { resolveUsWsUrl } from "../usApi";
import {
  getOptionTermEntry,
  REQUIRED_US_OPTION_TERMS,
  US_OPTION_GLOSSARY,
} from "../usOptionsGlossary";
import {
  classifyMoneyness,
  fmtGex,
  fmtGreek,
  fmtIntCount,
  fmtIvPct,
  fmtUsd,
  normalizeUsBarsForChart,
  pairChainRows,
} from "../usOptionsHelpers";

const FORBIDDEN_PATTERN =
  /\b(duckdb|redis|jwt|api|json|websocket|polygon|massive|opra|alembic|sql|parquet|fastapi|pydantic)\b|工程/i;

describe("US Options Glossary & Terminology Hygiene", () => {
  it("provides Chinese definitions for all 15 required international option acronyms without forbidden terms", () => {
    for (const term of REQUIRED_US_OPTION_TERMS) {
      const entry = getOptionTermEntry(term);
      expect(entry, `Missing glossary entry for ${term}`).not.toBeNull();
      expect(entry!.cnTitle.length).toBeGreaterThan(1);
      expect(entry!.summary.length).toBeGreaterThan(8);
    }

    for (const entry of Object.values(US_OPTION_GLOSSARY)) {
      expect(FORBIDDEN_PATTERN.test(entry.cnTitle)).toBe(false);
      expect(FORBIDDEN_PATTERN.test(entry.summary)).toBe(false);
    }
  });
});

describe("US Options Helpers & WebSocket URL Resolution", () => {
  it("guards NaN, Infinity, null, and undefined in all numeric formatters", () => {
    expect(fmtUsd(Number.NaN)).toBe("--");
    expect(fmtUsd(Infinity)).toBe("--");
    expect(fmtUsd(null)).toBe("--");
    expect(fmtUsd(142.5)).toBe("$142.50");

    expect(fmtIvPct(undefined)).toBe("--");
    expect(fmtIvPct(0.425)).toBe("42.5%");
    expect(fmtIvPct(42.5)).toBe("42.5%");

    expect(fmtGreek(Number.NaN)).toBe("--");
    expect(fmtGreek(0.51234, 2)).toBe("0.51");

    expect(fmtIntCount(Infinity)).toBe("--");
    expect(fmtIntCount(15200)).toBe("15.2k");

    expect(fmtGex(Number.NaN)).toBe("--");
    expect(fmtGex(2_500_000)).toBe("2.5M");
  });

  it("classifies ITM / ATM / OTM safely including zero spot/strike edge cases", () => {
    expect(classifyMoneyness(0, 100, "call")).toBe("OTM");
    expect(classifyMoneyness(100, 0, "put")).toBe("OTM");
    expect(classifyMoneyness(100, 100.3, "call")).toBe("ATM");
    expect(classifyMoneyness(90, 100, "call")).toBe("ITM");
    expect(classifyMoneyness(110, 100, "call")).toBe("OTM");
    expect(classifyMoneyness(110, 100, "put")).toBe("ITM");
    expect(classifyMoneyness(90, 100, "put")).toBe("OTM");
  });

  it("pairs call and put chains sorted by strike and marks ATM row", () => {
    const rows = pairChainRows(
      [
        {
          occ_symbol: "O:NVDA261218C00150000",
          underlying: "NVDA",
          strike: 150,
          expiration: "2026-12-18",
          option_type: "call",
          contract_type: "call",
        },
        {
          occ_symbol: "O:NVDA261218C00140000",
          underlying: "NVDA",
          strike: 140,
          expiration: "2026-12-18",
          option_type: "call",
          contract_type: "call",
        },
      ],
      [
        {
          occ_symbol: "O:NVDA261218P00140000",
          underlying: "NVDA",
          strike: 140,
          expiration: "2026-12-18",
          option_type: "put",
          contract_type: "put",
        },
      ],
      141
    );

    expect(rows.map((r) => r.strike)).toEqual([140, 150]);
    expect(rows[0].isAtm).toBe(true);
    expect(rows[0].call?.occ_symbol).toBe("O:NVDA261218C00140000");
    expect(rows[0].put?.occ_symbol).toBe("O:NVDA261218P00140000");
    expect(rows[1].put).toBeNull();
  });

  it("normalizes intraday YYYY-MM-DD HH:MM bars to ascending UTCTimestamp and filters invalid OHLC", () => {
    const intraday = normalizeUsBarsForChart(
      [
        { timestamp: "2026-12-01 09:45", open: 100, high: 102, low: 99, close: 101, volume: 1000 },
        { timestamp: "2026-12-01 09:30", open: 98, high: 100, low: 97, close: 100, volume: 900 },
        { timestamp: "2026-12-01 10:00", open: 0, high: 101, low: 99, close: 100, volume: 500 },
      ],
      "intraday"
    );
    expect(intraday.length).toBe(2);
    expect(typeof intraday[0].time).toBe("number");
    expect(Number(intraday[0].time)).toBeLessThan(Number(intraday[1].time));

    const daily = normalizeUsBarsForChart(
      [{ timestamp: "2026-12-01", open: 100, high: 103, low: 99, close: 102, volume: 5000 }],
      "day"
    );
    expect(daily[0].time).toBe("2026-12-01");
  });

  it("preserves seconds/fractional timestamps in intraday mode and sorts mixed daily timestamps uniformly", () => {
    const intradaySeconds = normalizeUsBarsForChart(
      [
        { timestamp: "2026-12-01 09:33:45.250", open: 101, high: 102, low: 100, close: 101, volume: 300 },
        { timestamp: "2026-12-01 09:33:15", open: 100, high: 101, low: 99, close: 100.5, volume: 200 },
        { timestamp: "2026-12-01 09:33", open: 99, high: 100, low: 98, close: 99.5, volume: 100 },
      ],
      "intraday"
    );
    expect(intradaySeconds.map((b) => b.time)).toEqual([
      Math.floor(Date.parse("2026-12-01T09:33:00Z") / 1000),
      Math.floor(Date.parse("2026-12-01T09:33:15Z") / 1000),
      Math.floor(Date.parse("2026-12-01T09:33:45.250Z") / 1000),
    ]);

    const mixedDaily = normalizeUsBarsForChart(
      [
        { timestamp: "2026-12-02T00:00:00Z", open: 102, high: 104, low: 101, close: 103, volume: 2000 },
        { timestamp: "2026-12-01", open: 100, high: 102, low: 99, close: 101, volume: 1000 },
        { timestamp: "2026-02-30", open: 100, high: 101, low: 99, close: 100, volume: 100 },
        { timestamp: "2026-99-99", open: 100, high: 101, low: 99, close: 100, volume: 100 },
      ],
      "day"
    );
    expect(mixedDaily.map((b) => b.time)).toEqual(["2026-12-01", "2026-12-02"]);
    expect(mixedDaily[0].sortKey).toBeLessThan(mixedDaily[1].sortKey);
  });

  it("strips /ws/v1 from WS_BASE in resolveUsWsUrl", () => {
    expect(resolveUsWsUrl(null, "ws://localhost:8000/ws/v1")).toBe(
      "ws://localhost:8000/ws/us/options"
    );
    expect(resolveUsWsUrl("abc-token", "wss://pgc.example/ws/v1/")).toBe(
      "wss://pgc.example/ws/us/options?token=abc-token"
    );
  });
});
