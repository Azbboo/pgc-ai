import type { ApiUsPositionItem } from "@pgc-ai/api-contract";
import { legBasis } from "./labReference";
import { legsToPositionPayload, type EditableLabLeg } from "@/lib/usLabHelpers";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import { daysToExpiry, matchesContract } from "./usSession";

// Matches the fixed multiplier used by the simulator and position service.
// This ledger does not support adjusted/non-standard contracts.
export const SIM_MULTIPLIER = 100;

export function validateCombination(legs: EditableLabLeg[], underlying: string, today: string) {
  if (!legs.length) return "请添加合约";
  for (const [idx, leg] of legs.entries()) {
    const which = `第 ${idx + 1} 腿`;
    const days = daysToExpiry(leg.expiration, today);
    if (!leg.expiration) return `${which}请填写到期日`;
    if (days == null) return `${which}到期日无效`;
    if (days < 0) return `${which}已到期，请修改到期日或移除这条腿`;
    if (!leg.strike) return `${which}请填写行权价`;
    if (!matchesContract(leg, underlying, leg.expiration) || leg.strike < 0.5) {
      return `${which}合约与标的、日期或行权价不符，请核对`;
    }
    if (!Number.isInteger(leg.contracts) || leg.contracts < 1 || leg.contracts > 10000) return `${which}张数需为 1 到 10000`;
    if (!Number.isFinite(leg.entry_price * leg.contracts * SIM_MULTIPLIER) || leg.entry_price < 0.01 || Number(leg.entry_price.toFixed(2)) !== leg.entry_price) {
      return `${which}请填写有效入场价，最多两位小数`;
    }
    if (!Number.isFinite(leg.iv) || leg.iv < 0.01 || leg.iv > 5) return `${which}请填写 1% 至 500% 的隐含波动率`;
  }
  return null;
}

type Execution = Pick<EditableLabLeg, "entry_price" | "side" | "contracts">;
export function premiumCash(leg: Execution) {
  return (leg.side === "BUY" ? -1 : 1) * leg.entry_price * leg.contracts * SIM_MULTIPLIER;
}

export function settlement(leg: Execution, close?: number | null) {
  if (close == null || !Number.isFinite(close) || close < 0) return null;
  const change = leg.side === "BUY" ? close - leg.entry_price : leg.entry_price - close;
  const pnl = change * leg.contracts * SIM_MULTIPLIER;
  if (!Number.isFinite(pnl)) return null;
  const [a, b] = leg.side === "BUY" ? [close, leg.entry_price] : [leg.entry_price, close];
  return {
    pnl,
    formula: `(${fmtUsd(a)} − ${fmtUsd(b)}) × ${leg.contracts} × ${SIM_MULTIPLIER}`,
  };
}

export function positionPayload(underlying: string, groupId: string, name: string, legs: EditableLabLeg[], reason: string) {
  const base = legsToPositionPayload(underlying, groupId, name, legs);
  return {
    ...base,
    legs: base.legs.map((row, i) => ({
      ...row,
      review_note: [
        name,
        `第 ${i + 1}/${legs.length} 腿`,
        legBasis(legs[i]),
        `隐含波动率 ${+(legs[i].iv * 100).toFixed(2)}%`,
        reason.trim(),
      ].filter(Boolean).join(" · ").slice(0, 512),
    })),
  };
}

export function strategyGroup(row: ApiUsPositionItem) {
  return `${row.underlying}/${row.strategy_group_id || row.strategy_id || row.position_id}`;
}
