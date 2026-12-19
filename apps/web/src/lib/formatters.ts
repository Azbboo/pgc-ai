/** Zero-NaN, Zero-Infinity, Zero-undefined financial formatting & clipboard helpers. */

export function safeNum(val: unknown, fallback = 0): number {
  if (typeof val === "number") {
    return Number.isFinite(val) ? val : fallback;
  }
  if (typeof val === "string" && val.trim() !== "") {
    const n = Number(val);
    return Number.isFinite(n) ? n : fallback;
  }
  return fallback;
}

export function safeDiv(numerator: number, denominator: number, fallback = 0): number {
  const n = safeNum(numerator, 0);
  const d = safeNum(denominator, 0);
  if (Math.abs(d) < 1e-9) return fallback;
  const r = n / d;
  return Number.isFinite(r) ? r : fallback;
}

export function fmtPrice(val: unknown, digits = 2): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return "--";
  return n.toFixed(digits);
}

export function fmtPct(val: unknown, digits = 2, showPlus = true): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return "--";
  const sign = showPlus && n > 0 ? "+" : "";
  return `${sign}${n.toFixed(digits)}%`;
}

export function fmtRatio(val: unknown, digits = 2): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return "--";
  return `${n.toFixed(digits)}x`;
}

export function fmtRR(val: unknown): string {
  const n = safeNum(val, 0);
  if (!Number.isFinite(n) || n <= 0) return "0.0 : 1";
  return `${n.toFixed(2)} : 1`;
}

export function computeLocalOdds(
  currentPrice: number,
  trigPrice: number,
  stopPrice: number,
  targetPrice: number,
  riskBudgetPct: number
) {
  const cur = Math.max(0.01, safeNum(currentPrice, 1));
  const trig = Math.max(0.01, safeNum(trigPrice, cur));
  const stop = Math.max(0.01, safeNum(stopPrice, trig * 0.94));
  const target = Math.max(0.01, safeNum(targetPrice, trig * 1.15));
  const budget = Math.min(5, Math.max(0.5, safeNum(riskBudgetPct, 1.5)));

  const lowRisk = Math.max(0, trig - stop);
  const lowReward = Math.max(0, target - trig);
  const lowStopPct = safeDiv(lowRisk, trig, 0) * 100;
  const lowUpsidePct = safeDiv(lowReward, trig, 0) * 100;
  const lowRR = lowRisk > 1e-6 ? safeDiv(lowReward, lowRisk, 0) : 0;
  const suggestedPosPct =
    lowRR < 1.2 || lowRisk <= 1e-6
      ? 0
      : Math.min(35, Math.max(0, safeDiv(budget, Math.max(lowStopPct, 1), 0) * 100));

  // +5% Chase always anchored above max(currentPrice, trigPrice) so falling-knife stops never distort R:R
  const chaseEntry = Number((Math.max(cur, trig) * 1.05).toFixed(2));
  const chaseRisk = Math.max(0.01, chaseEntry - stop);
  const chaseReward = Math.max(0, target - chaseEntry);
  const chaseStopPct = safeDiv(chaseRisk, chaseEntry, 0) * 100;
  const chaseUpsidePct = safeDiv(chaseReward, chaseEntry, 0) * 100;
  const chaseRR = chaseRisk > 1e-6 ? safeDiv(chaseReward, chaseRisk, 0) : 0;

  return {
    lowStopPct: Number(lowStopPct.toFixed(2)),
    lowUpsidePct: Number(lowUpsidePct.toFixed(2)),
    lowRR: Number(lowRR.toFixed(2)),
    suggestedPosPct: Number(suggestedPosPct.toFixed(1)),
    chaseEntry,
    chaseStopPct: Number(chaseStopPct.toFixed(2)),
    chaseUpsidePct: Number(chaseUpsidePct.toFixed(2)),
    chaseRR: Number(chaseRR.toFixed(2)),
  };
}

/** Robust clipboard writer with execCommand('copy') fallback per AC-05. */
export async function copyTextSafe(text: string, allowed: () => boolean = () => true): Promise<boolean> {
  if (!allowed()) return false;
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below
  }
  if (!allowed()) return false;
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    try {
      ta.focus();
      ta.select();
      return allowed() && document.execCommand("copy");
    } finally {
      document.body.removeChild(ta);
    }
  } catch {
    return false;
  }
}
