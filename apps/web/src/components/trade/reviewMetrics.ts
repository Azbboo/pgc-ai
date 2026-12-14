import { amount, type Fill, type Position, type Posting } from "./journal";

const positive = (n?: number | null): n is number => n != null && Number.isFinite(n) && n > 0;

export function executionDifference(fill: Fill) {
  const snapshot = fill.plan_snapshot;
  if (!snapshot?.version) return null;
  const { low, high, stop, target } = snapshot;
  const price = fill.price;
  if (!positive(price)) return null;
  if (fill.side === "sell") {
    if (positive(stop) && positive(target) && stop >= target) return "防守与目标价位冲突";
    if (positive(stop) && price <= stop) return "卖出价在防守价或以下";
    if (positive(target) && price >= target) return "卖出价在目标价或以上";
    return positive(stop) && positive(target) ? "卖出价在防守与目标之间" : null;
  }
  if (!positive(low) || !positive(high) || high < low) return null;
  const gap = price < low ? price - low : price > high ? price - high : 0;
  if (!gap) return low === high ? "买入价与观察价一致" : "买入价在观察区间内";
  const anchor = low === high ? "观察价" : gap < 0 ? "区间下沿" : "区间上沿";
  return "买入价" + (gap < 0 ? "低于" : "高于") + anchor + " " + amount(Math.abs(gap), false, 4) + " 元";
}

export function latestThesis(fills: Fill[]) {
  return fills.reduce<Fill | undefined>((last, f) => {
    if (!f.thesis) return last;
    return !last || (f.review_seq ?? 0) >= (last.review_seq ?? 0) ? f : last;
  }, undefined);
}

export function cycleHistory(fills: Fill[], adjustments: Posting[] = []) {
  const changes = new Map<number, Posting[]>();
  for (const posting of adjustments) {
    if (posting.category === "cash" || !posting.holding_seq) continue;
    const list = changes.get(posting.holding_seq) ?? [];
    list.push(posting);
    changes.set(posting.holding_seq, list);
  }
  type Cycle = {
    changes: Posting[];
    symbol: string;
    name: string;
    rows: Fill[];
    quantity: number;
    realized: number | null;
  };
  const active = new Map<string, Cycle>();
  const cycles: Cycle[] = [];
  // Journal order is Shanghai execution time with sequence breaking same-minute ties.
  for (const fill of fills) {
    const key = (fill.book_id ?? "main") + "/" + fill.symbol;
    let cycle = active.get(key);
    if (!cycle) {
      cycle = {
        changes: changes.get(fill.holding_seq ?? -1) ?? [],
        symbol: fill.symbol,
        name: fill.name,
        rows: [],
        quantity: 0,
        realized: null,
      };
      cycles.push(cycle);
      active.set(key, cycle);
    }
    cycle.rows.push(fill);
    cycle.quantity =
      fill.position_after ?? cycle.quantity + (fill.side === "buy" ? fill.quantity : -fill.quantity);
    if (fill.realized != null) cycle.realized = (cycle.realized ?? 0) + fill.realized;
    if (!cycle.quantity) active.delete(key);
  }
  for (const cycle of active.values()) {
    const last = cycle.rows.at(-1)!;
    const adjustment = cycle.changes.at(-1);
    if (adjustment?.category === "shares" && adjustment.at > last.at) cycle.quantity = adjustment.quantity;
  }
  return cycles.sort((a, b) => {
    const last = a.rows[a.rows.length - 1],
      next = b.rows[b.rows.length - 1];
    return next.at.localeCompare(last.at) || next.seq - last.seq;
  });
}

export function concentration(positions: Position[]) {
  const known = positions.filter(
    (p) => positive(p.close) && p.valuation != null && Number.isFinite(p.valuation)
  );
  const covered = new Set(known);
  const missing = positions.filter((p) => !covered.has(p));
  const ranked = [...positions].sort((a, b) => b.cost - a.cost);
  const total = ranked.reduce((sum, p) => sum + p.cost, 0);
  const byIndustry = new Map<string, { industry: string; cost: number; stocks: Position[] }>();
  let unknown = 0;
  for (const p of ranked) {
    const key = p.industry?.trim();
    if (!key || ["未知", "其他", "未分类", "-", "—"].includes(key)) {
      unknown++;
      continue;
    }
    const group = byIndustry.get(key) ?? { industry: key, cost: 0, stocks: [] };
    group.cost += p.cost;
    group.stocks.push(p);
    byIndustry.set(key, group);
  }
  const share = (value: number) => (positive(total) && Number.isFinite(value) ? (100 * value) / total : null);
  return {
    total,
    ranked,
    missing,
    unknown,
    share,
    coverage: share(known.reduce((sum, p) => sum + p.cost, 0)),
    valuation:
      positions.length && !missing.length ? known.reduce((sum, p) => sum + (p.valuation ?? 0), 0) : null,
    industries: [...byIndustry.values()].sort((a, b) => b.cost - a.cost),
  };
}
