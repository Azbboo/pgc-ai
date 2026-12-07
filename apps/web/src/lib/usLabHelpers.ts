import type {
  ApiUsFlowEventItem,
  ApiUsLabLegInput,
  ApiUsLabSimulateRequest,
  ApiUsLabSimulateResponse,
  ApiUsOptionContractItem,
  ApiUsUniverseSymbolItem,
} from "@pgc-ai/api-contract";
import { safeNum } from "./formatters";
import { formatOccSymbol, isValidCalendarDate, parseOccSymbol } from "./usOptionsHelpers";

export type UsFlowSentimentFilter = "ALL" | "BULLISH" | "BEARISH" | "NEUTRAL";
export type UsFlowTagFilter = "ALL" | "SWEEP" | "BLOCK" | "UNUSUAL_VOL" | "SNAPSHOT_SPIKE";

export interface UsFlowFilterState {
  underlying: string;
  minPremium: number;
  sentiment: UsFlowSentimentFilter;
  minDte: number | null;
  maxDte: number | null;
  volGtOiOnly: boolean;
  flowTag: UsFlowTagFilter;
}

export type UsStrategyPresetId =
  | "SINGLE"
  | "VERTICAL_SPREAD"
  | "STRADDLE"
  | "STRANGLE"
  | "IRON_CONDOR"
  | "CUSTOM";

export interface EditableLabLeg {
  id: string;
  underlying: string;
  occ_symbol: string;
  option_type: "call" | "put";
  side: "BUY" | "SELL";
  strike: number;
  expiration: string;
  contracts: number;
  entry_price: number;
  iv: number;
  dte: number;
}

export const US_STRATEGY_PRESETS: Array<{ id: UsStrategyPresetId; label: string }> = [
  { id: "SINGLE", label: "单腿方向" },
  { id: "VERTICAL_SPREAD", label: "垂直价差" },
  { id: "STRADDLE", label: "跨式组合" },
  { id: "STRANGLE", label: "宽跨式" },
  { id: "IRON_CONDOR", label: "铁鹰组合" },
  { id: "CUSTOM", label: "自定义" },
];

export const FLOW_TAG_LABELS: Record<string, string> = {
  SWEEP: "跨市场扫单",
  BLOCK: "大宗成交",
  UNUSUAL_VOL: "异常放量",
  SNAPSHOT_SPIKE: "快照脉冲",
};

export function defaultExpirationDate(daysOut = 14): string {
  const d = new Date(Date.now() + Math.max(1, daysOut) * 86400_000);
  return d.toISOString().slice(0, 10);
}

export function computeDteFromExpiration(expiration: string): number {
  const m = expiration.trim().match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) return 0;
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  if (!isValidCalendarDate(year, month, day)) return 0;
  const targetMs = Date.UTC(year, month - 1, day, 16, 0, 0);
  if (!Number.isFinite(targetMs)) return 0;
  return Math.max(0, Math.ceil((targetMs - Date.now()) / 86400_000));
}

export function parseIntegerDteInput(raw: string | number | null | undefined): number | null {
  if (raw === null || raw === undefined) return null;
  const trimmed = typeof raw === "number" ? (Number.isFinite(raw) ? String(raw) : "") : raw.trim();
  if (trimmed === "") return null;
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return null;
  return Math.max(0, Math.floor(num));
}

export function parseSortOrderInput(raw: string): number {
  const trimmed = raw.trim();
  if (trimmed === "") return 100;
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return 100;
  return Math.max(0, Math.min(9999, Math.round(num)));
}

export function matchStrategyPreset(strategyType: string | undefined | null): UsStrategyPresetId {
  const upperType = (strategyType || "CUSTOM").trim().toUpperCase();
  return US_STRATEGY_PRESETS.find((p) => p.id === upperType)?.id ?? "CUSTOM";
}

export function buildUniverseSymbolList(
  usUniverse: ApiUsUniverseSymbolItem[],
  activeUnderlying: string
): string[] {
  const syms = usUniverse.map((u) => u.symbol.toUpperCase());
  for (const fb of ["NVDA", "SPY", "QQQ", "AAPL", "TSLA"]) {
    if (!syms.includes(fb)) syms.push(fb);
  }
  const cleanUl = activeUnderlying.trim().toUpperCase();
  if (cleanUl && !syms.includes(cleanUl)) syms.unshift(cleanUl);
  return syms;
}

export function mergeAndFilterFlowEvents(
  wsEvents: ApiUsFlowEventItem[],
  restEvents: ApiUsFlowEventItem[],
  filters: UsFlowFilterState
): ApiUsFlowEventItem[] {
  const dedup = new Map<string, ApiUsFlowEventItem>();
  for (const ev of wsEvents) {
    if (ev?.event_id && !dedup.has(ev.event_id)) {
      dedup.set(ev.event_id, ev);
    }
  }
  for (const ev of restEvents) {
    if (ev?.event_id && !dedup.has(ev.event_id)) {
      dedup.set(ev.event_id, ev);
    }
  }

  const targetUl = filters.underlying.trim().toUpperCase();
  const minPrem = Math.max(0, safeNum(filters.minPremium, 0));
  const minDte = parseIntegerDteInput(filters.minDte);
  const maxDte = parseIntegerDteInput(filters.maxDte);

  return Array.from(dedup.values()).filter((ev) => {
    if (targetUl && targetUl !== "ALL" && ev.underlying.toUpperCase() !== targetUl) {
      return false;
    }
    if (safeNum(ev.notional_usd, 0) < minPrem) {
      return false;
    }
    if (filters.sentiment !== "ALL" && ev.side_sentiment.toUpperCase() !== filters.sentiment) {
      return false;
    }
    const dte = safeNum(ev.dte, 0);
    if (minDte !== null && dte < minDte) return false;
    if (maxDte !== null && dte > maxDte) return false;
    if (filters.volGtOiOnly && !ev.vol_gt_oi) return false;
    if (filters.flowTag !== "ALL" && ev.flow_tag.toUpperCase() !== filters.flowTag) {
      return false;
    }
    return true;
  });
}

export function flowEventToLabDraft(ev: ApiUsFlowEventItem): {
  draftId: string;
  underlying: string;
  strategyName: string;
  strategyType: string;
  legs: ApiUsLabLegInput[];
} {
  const occ = ev.occ_symbol || ev.option_symbol || formatOccSymbol(ev.underlying, ev.expiration, ev.option_type, ev.strike);
  const price = safeNum(ev.last_price, 0) > 0
    ? ev.last_price
    : safeNum(ev.ask, 0) > 0
    ? ev.ask
    : Math.max(0.5, safeNum(ev.bid, 0.5));
  const ivRaw = safeNum(ev.iv, 0.38);
  const iv = ivRaw > 5 ? ivRaw / 100 : ivRaw > 0 ? ivRaw : 0.38;

  return {
    draftId: `flow-${ev.event_id}`,
    underlying: ev.underlying.toUpperCase(),
    strategyName: `${ev.underlying.toUpperCase()} ${ev.strike}${ev.option_type === "call" ? "C" : "P"} 异动跟单`,
    strategyType: "CUSTOM",
    legs: [
      {
        underlying: ev.underlying.toUpperCase(),
        occ_symbol: occ,
        option_symbol: occ,
        option_type: ev.option_type,
        contract_type: ev.option_type,
        side: ev.aggressor === "SELL_BID" ? "SELL" : "BUY",
        strike: ev.strike,
        expiration: ev.expiration,
        dte: ev.dte,
        contracts: 1,
        quantity: 1,
        entry_price: Number(price.toFixed(2)),
        iv: Number(iv.toFixed(4)),
      },
    ],
  };
}

export function normalizeLabLeg(
  raw: ApiUsLabLegInput,
  fallbackUnderlying: string,
  fallbackExpiration: string,
  index = 0
): EditableLabLeg {
  const ul = (raw.underlying || fallbackUnderlying || "NVDA").trim().toUpperCase();
  const parsed = raw.occ_symbol || raw.option_symbol ? parseOccSymbol(raw.occ_symbol || raw.option_symbol || "") : null;
  const optRaw = (raw.option_type || raw.contract_type || parsed?.optionType || "call").toLowerCase();
  const optionType: "call" | "put" = optRaw.startsWith("p") ? "put" : "call";
  const strike = Math.max(0.5, safeNum(raw.strike, parsed?.strike ?? 100));
  const expiration = (raw.expiration || parsed?.expiration || fallbackExpiration || defaultExpirationDate()).slice(0, 10);
  const contracts = Math.max(1, Math.round(safeNum(raw.contracts ?? raw.quantity, 1)));
  const entryPrice = Math.max(0.01, safeNum(raw.entry_price, 2.5));
  const ivRaw = safeNum(raw.iv, 0.38);
  const iv = ivRaw > 5 ? Math.min(5, ivRaw / 100) : ivRaw > 0 && ivRaw <= 5 ? ivRaw : 0.38;
  const dte = raw.dte != null && Number.isFinite(raw.dte) && raw.dte >= 0 ? Math.round(raw.dte) : computeDteFromExpiration(expiration);
  const occ = formatOccSymbol(ul, expiration, optionType, strike);

  return {
    id: `leg-${index}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
    underlying: ul,
    occ_symbol: occ,
    option_type: optionType,
    side: raw.side === "SELL" ? "SELL" : "BUY",
    strike: Number(strike.toFixed(2)),
    expiration,
    contracts,
    entry_price: Number(entryPrice.toFixed(2)),
    iv: Number(iv.toFixed(4)),
    dte,
  };
}

export function normalizeLabLegs(
  legs: ApiUsLabLegInput[],
  fallbackUnderlying: string,
  fallbackExpiration: string
): EditableLabLeg[] {
  return legs.map((l, idx) => normalizeLabLeg(l, fallbackUnderlying, fallbackExpiration, idx));
}

function pickNearestContract(
  contracts: ApiUsOptionContractItem[],
  targetStrike: number
): ApiUsOptionContractItem | null {
  if (contracts.length === 0) return null;
  let best = contracts[0];
  let bestDiff = Math.abs(best.strike - targetStrike);
  for (const c of contracts) {
    const d = Math.abs(c.strike - targetStrike);
    if (d < bestDiff) {
      best = c;
      bestDiff = d;
    }
  }
  return best;
}

function contractToLeg(
  c: ApiUsOptionContractItem | null,
  side: "BUY" | "SELL",
  optionType: "call" | "put",
  underlying: string,
  fallbackStrike: number,
  expiration: string,
  idx: number
): EditableLabLeg {
  if (c) {
    const mid = safeNum(c.mid, 0);
    const ask = safeNum(c.ask, 0);
    const last = safeNum(c.last, 0);
    const entry = mid > 0 ? mid : ask > 0 ? ask : last > 0 ? last : 2.5;
    const ivRaw = safeNum(c.iv ?? c.implied_volatility, 0.38);
    const iv = ivRaw > 5 ? ivRaw / 100 : ivRaw > 0 ? ivRaw : 0.38;
    return {
      id: `leg-${idx}-${c.occ_symbol}`,
      underlying: c.underlying || underlying,
      occ_symbol: c.occ_symbol || formatOccSymbol(underlying, expiration, optionType, c.strike),
      option_type: optionType,
      side,
      strike: c.strike,
      expiration: c.expiration || expiration,
      contracts: 1,
      entry_price: Number(entry.toFixed(2)),
      iv: Number(iv.toFixed(4)),
      dte: computeDteFromExpiration(c.expiration || expiration),
    };
  }
  const strike = Math.max(1, Math.round(fallbackStrike));
  return {
    id: `leg-${idx}-${optionType}-${strike}`,
    underlying,
    occ_symbol: formatOccSymbol(underlying, expiration, optionType, strike),
    option_type: optionType,
    side,
    strike,
    expiration,
    contracts: 1,
    entry_price: 2.5,
    iv: 0.38,
    dte: computeDteFromExpiration(expiration),
  };
}

export function buildPresetLegs(
  preset: UsStrategyPresetId,
  underlying: string,
  spotPrice: number,
  expiration: string,
  calls: ApiUsOptionContractItem[] = [],
  puts: ApiUsOptionContractItem[] = []
): EditableLabLeg[] {
  const ul = underlying.trim().toUpperCase() || "NVDA";
  const spot = Number.isFinite(spotPrice) && spotPrice > 0 ? spotPrice : 130;
  const step = spot >= 300 ? 10 : spot >= 100 ? 5 : 2;
  const atm = Math.round(spot / step) * step;

  if (preset === "VERTICAL_SPREAD") {
    const longC = pickNearestContract(calls, atm);
    const shortC = pickNearestContract(calls, atm + step * 2);
    return [
      contractToLeg(longC, "BUY", "call", ul, atm, expiration, 0),
      contractToLeg(shortC, "SELL", "call", ul, atm + step * 2, expiration, 1),
    ];
  }
  if (preset === "STRADDLE") {
    const c = pickNearestContract(calls, atm);
    const p = pickNearestContract(puts, atm);
    return [
      contractToLeg(c, "BUY", "call", ul, atm, expiration, 0),
      contractToLeg(p, "BUY", "put", ul, atm, expiration, 1),
    ];
  }
  if (preset === "STRANGLE") {
    const c = pickNearestContract(calls, atm + step * 2);
    const p = pickNearestContract(puts, Math.max(1, atm - step * 2));
    return [
      contractToLeg(c, "BUY", "call", ul, atm + step * 2, expiration, 0),
      contractToLeg(p, "BUY", "put", ul, Math.max(1, atm - step * 2), expiration, 1),
    ];
  }
  if (preset === "IRON_CONDOR") {
    const pLong = pickNearestContract(puts, Math.max(1, atm - step * 4));
    const pShort = pickNearestContract(puts, Math.max(2, atm - step * 2));
    const cShort = pickNearestContract(calls, atm + step * 2);
    const cLong = pickNearestContract(calls, atm + step * 4);
    return [
      contractToLeg(pLong, "BUY", "put", ul, Math.max(1, atm - step * 4), expiration, 0),
      contractToLeg(pShort, "SELL", "put", ul, Math.max(2, atm - step * 2), expiration, 1),
      contractToLeg(cShort, "SELL", "call", ul, atm + step * 2, expiration, 2),
      contractToLeg(cLong, "BUY", "call", ul, atm + step * 4, expiration, 3),
    ];
  }

  const singleC = pickNearestContract(calls, atm);
  return [contractToLeg(singleC, "BUY", "call", ul, atm, expiration, 0)];
}

export function clampSpotShiftPct(val: number): number {
  const n = safeNum(val, 0);
  return Math.max(-30, Math.min(30, Number(n.toFixed(1))));
}

export function clampIvShiftPct(val: number): number {
  const n = safeNum(val, 0);
  return Math.max(-50, Math.min(50, Math.round(n)));
}

export function clampDteOffset(val: number, maxDte: number): number {
  const cap = Math.max(0, Math.round(safeNum(maxDte, 30)));
  const n = Math.round(safeNum(val, 0));
  return Math.max(0, Math.min(cap, n));
}

export function buildSimulateRequest(
  underlying: string,
  baseSpot: number,
  spotShiftPct: number,
  ivShiftPct: number,
  dteOffset: number,
  legs: EditableLabLeg[]
): ApiUsLabSimulateRequest {
  const ul = underlying.trim().toUpperCase() || "NVDA";
  const spotValid = Number.isFinite(baseSpot) && baseSpot > 0 ? baseSpot : null;
  const shiftPct = clampSpotShiftPct(spotShiftPct);
  const effectiveSpot = spotValid !== null ? Number((spotValid * (1 + shiftPct / 100)).toFixed(4)) : null;
  const ivShiftDecimal = Number((clampIvShiftPct(ivShiftPct) / 100).toFixed(4));
  const maxLegDte = legs.reduce((acc, l) => Math.max(acc, safeNum(l.dte, 0)), 30);

  return {
    underlying: ul,
    spot_price: effectiveSpot && effectiveSpot > 0 ? effectiveSpot : null,
    iv_shift: ivShiftDecimal,
    dte_offset: clampDteOffset(dteOffset, maxLegDte),
    legs: legs.map((l) => ({
      underlying: ul,
      occ_symbol: formatOccSymbol(ul, l.expiration, l.option_type, l.strike),
      option_symbol: formatOccSymbol(ul, l.expiration, l.option_type, l.strike),
      option_type: l.option_type,
      contract_type: l.option_type,
      side: l.side,
      strike: Math.max(0.5, safeNum(l.strike, 100)),
      expiration: l.expiration,
      contracts: Math.max(1, Math.round(safeNum(l.contracts, 1))),
      quantity: Math.max(1, Math.round(safeNum(l.contracts, 1))),
      entry_price: Math.max(0, safeNum(l.entry_price, 0)),
      iv: Math.max(0.01, Math.min(5, safeNum(l.iv, 0.38))),
      dte: Math.max(0, Math.round(safeNum(l.dte, 14))),
    })),
  };
}

export function sanitizeFiniteSeries(values: number[] | undefined | null): number[] {
  if (!Array.isArray(values)) return [];
  return values.map((v) => (Number.isFinite(v) ? v : 0));
}

export function isSimResultRenderable(res: ApiUsLabSimulateResponse | null): boolean {
  if (!res) return false;
  return (
    Array.isArray(res.spot_grid) &&
    res.spot_grid.length >= 2 &&
    Array.isArray(res.expiration_pnl) &&
    res.expiration_pnl.length === res.spot_grid.length
  );
}

export function legsToStrategyPayload(
  underlying: string,
  name: string,
  preset: UsStrategyPresetId,
  notes: string,
  legs: EditableLabLeg[]
) {
  return {
    underlying,
    strategy_name: name,
    strategy_type: preset,
    notes,
    legs: legs.map((l) => ({
      underlying,
      occ_symbol: formatOccSymbol(underlying, l.expiration, l.option_type, l.strike),
      option_type: l.option_type,
      side: l.side,
      strike: l.strike,
      expiration: l.expiration,
      contracts: l.contracts,
      quantity: l.contracts,
      entry_price: l.entry_price,
      iv: l.iv,
    })),
  };
}

export function legsToPositionPayload(
  underlying: string,
  groupId: string,
  strategyName: string,
  legs: EditableLabLeg[]
) {
  return {
    underlying,
    strategy_group_id: groupId,
    review_note: strategyName,
    legs: legs.map((l) => {
      const occ = formatOccSymbol(underlying, l.expiration, l.option_type, l.strike);
      const safeEntry = Number.isFinite(l.entry_price) && l.entry_price >= 0 ? l.entry_price : 1;
      return {
        underlying,
        occ_symbol: occ,
        option_symbol: occ,
        option_type: l.option_type,
        side: l.side,
        strike: l.strike,
        expiration: l.expiration,
        contracts: Math.max(1, Math.round(l.contracts)),
        quantity: Math.max(1, Math.round(l.contracts)),
        entry_price: safeEntry,
        strategy_group_id: groupId,
      };
    }),
  };
}
