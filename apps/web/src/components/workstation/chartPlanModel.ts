import type { Plan, Fill } from "@/components/trade/journal";
import type { Level, Terms } from "@/components/trade/planModel";

export function selectChartPlan(plans: Plan[], symbol: string, id: string | null, strict = false) {
  const choices = plans.filter((p) => p.symbol === symbol);
  return choices.find((p) => p.id === id) ?? (strict ? undefined : choices[0]);
}

export function amendLevel(terms: Terms, level: Level, price: number): Terms {
  const scenarios = terms.scenarios.map((s, i) => (i === terms.primary ? { ...s, [level]: price } : s));
  return { ...terms, scenarios };
}

export function fillGroups(fills: Fill[], symbol: string) {
  const days = new Map<string, Fill[]>();
  for (const f of fills) {
    if (f.symbol !== symbol) continue;
    const day = f.at.slice(0, 10);
    const dayFills = days.get(day) ?? [];
    dayFills.push(f);
    days.set(day, dayFills);
  }
  return days;
}

/** Keep labels legible when several levels lie within one tick. Lines always stay at the actual price. */
export function spreadLabels(rows: { y: number; id: string }[], height: number, size = 23) {
  const byY = rows.slice().sort((a, b) => a.y - b.y);
  const positions: Record<string, number> = {};
  const gap = Math.max(0, Math.min(size, height / Math.max(1, byY.length)));
  let cursor = gap / 2;
  for (const [i, row] of byY.entries()) {
    const end = height - gap * (byY.length - i - 0.5);
    positions[row.id] = Math.min(end, Math.max(row.y, cursor));
    cursor = positions[row.id] + gap;
  }
  return positions;
}
