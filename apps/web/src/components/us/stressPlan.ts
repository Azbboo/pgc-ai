import type {
  ApiStressCase,
  ApiStressCandidate,
  ApiStressRequest,
  ApiUsOptionChainResponse,
} from "@pgc-ai/api-contract";
import { parseOccSymbol, normalizeOccUnderlying } from "@/lib/usOptionsHelpers";
import { daysToExpiry } from "./usSession";
import { labReference } from "./labReference";
import { contractInputs } from "@/lib/usContractInputs";
import type { EditableLabLeg } from "@/lib/usLabHelpers";

export interface ComparisonProps {
  symbol: string;
  name: string;
  price: number;
  day: string;
  chain: ApiUsOptionChainResponse | null;
  source: string | null;
  legs: EditableLabLeg[];
  valid: boolean;
  shift: number;
  iv: number;
  days: number;
}
export const cases: Record<string, ApiStressCase[]> = {
  财报: [
    { name: "超预期", move_pct: 8, iv_points: -12, days: 1 },
    { name: "价格持平", move_pct: 0, iv_points: -12, days: 1 },
    { name: "低于预期", move_pct: -8, iv_points: -12, days: 1 },
  ],
  宏观: [
    { name: "波动放大", move_pct: -5, iv_points: 8, days: 2 },
    { name: "缓和反弹", move_pct: 4, iv_points: -4, days: 2 },
    { name: "横盘一周", move_pct: 0, iv_points: 0, days: 7 },
  ],
  当日: [
    { name: "盘中上冲", move_pct: 3, iv_points: 3, days: 0 },
    { name: "波动回落", move_pct: 0, iv_points: -5, days: 0 },
    { name: "盘中回撤", move_pct: -3, iv_points: 6, days: 0 },
  ],
};

export function createComparison(p: ComparisonProps): ApiStressRequest {
  const first = Math.min(...p.legs.map((l) => l.dte));
  const source = p.source?.trim().slice(0, 100) || "手动假设";
  return {
    version: "v1",
    underlying: p.symbol,
    valuation_date: p.day,
    spot: p.price,
    fee_per_contract: 0,
    slippage_per_share: 0,
    rate_pct: 4.5,
    source_label: source,
    snapshot_id: labReference(p.chain)?.id || "",
    candidates: [],
    shocks: [
      { name: "沙盘假设", move_pct: p.shift, iv_points: p.iv, days: p.days },
      ...(first === 0 ? cases.当日 : cases.财报),
    ],
  };
}

export function pinCandidate(p: ComparisonProps, prior?: ApiStressRequest): ApiStressRequest {
  const a = prior?.underlying === p.symbol && prior.valuation_date === p.day ? prior : createComparison(p);
  const chain = a.snapshot_id && a.snapshot_id === labReference(p.chain)?.id ? p.chain : null;
  const matched = new Map(chain?.contracts?.map((c) => [c.occ_symbol, c]));
  const base = p.name.trim().slice(0, 75) || p.symbol + " 组合";
  let name = base;
  for (let i = 2; a.candidates.some((c) => c.name === name); i++) name = base + " " + i;
  const candidate: ApiStressCandidate = {
    name,
    legs: p.legs.map((l) => {
      const c = matched.get(l.occ_symbol);
      const values = c ? contractInputs(c) : null;
      const same =
        !l.assumed &&
        l.reference?.id === a.snapshot_id &&
        values &&
        l.entry_price === values.entry_price &&
        l.iv === values.iv;
      return {
        occ_symbol: l.occ_symbol,
        entry_price: l.entry_price,
        iv: l.iv,
        side: l.side,
        contracts: l.contracts,
        basis: same ? "chain" : "assumed",
      };
    }),
  };
  return { ...a, candidates: [...a.candidates, candidate] };
}

export function validateComparison(a: ApiStressRequest) {
  if (!a.candidates.length || a.candidates.length > 4 || !a.shocks.length || a.shocks.length > 10)
    return "请选择一至四组方案和一至十个情景";
  if ((daysToExpiry(a.valuation_date, a.valuation_date) ?? -1) !== 0) return "请核对估值日期";
  for (const c of a.candidates) {
    if (!c.name.trim() || c.name.length > 80 || !c.legs.length || c.legs.length > 32)
      return "请核对方案名称与合约数量";
    for (const l of c.legs) {
      const occ = parseOccSymbol(l.occ_symbol);
      if (
        !occ ||
        occ.underlying !== normalizeOccUnderlying(a.underlying) ||
        occ.expiration < a.valuation_date
      )
        return "请核对方案的标的和到期日";
      if (
        !Number.isInteger(l.contracts) ||
        l.contracts < 1 ||
        l.contracts > 10000 ||
        !Number.isFinite(l.iv) ||
        l.iv < 0.01 ||
        l.iv > 5 ||
        !Number.isFinite(l.entry_price) ||
        l.entry_price <= 0 ||
        l.entry_price > 100000
      )
        return "请核对各腿张数、入场价与波动率";
    }
  }
  if (
    ![
      a.spot,
      a.fee_per_contract,
      a.slippage_per_share,
      a.rate_pct,
      ...a.shocks.flatMap((c) => [c.move_pct, c.days, c.iv_points]),
    ].every(Number.isFinite)
  )
    return "请填完所有参数";
  if (
    a.spot <= 0 ||
    a.spot > 1_000_000 ||
    a.fee_per_contract < 0 ||
    a.fee_per_contract > 500 ||
    a.slippage_per_share < 0 ||
    a.slippage_per_share > 100 ||
    a.rate_pct < -10 ||
    a.rate_pct > 50
  )
    return "请核对标的价、费率和滑点范围";
  if (
    a.shocks.some(
      (c) =>
        !c.name.trim() ||
        c.days < 0 ||
        c.days > 3650 ||
        !Number.isInteger(c.days) ||
        c.move_pct < -95 ||
        c.move_pct > 300 ||
        Math.abs(c.iv_points) > 200
    )
  )
    return "请核对情景名称、涨跌、波动和自然日范围";
  for (const group of [a.shocks, a.candidates]) {
    if (new Set(group.map((g) => g.name.trim())).size !== group.length) return "请用不同名称区分方案或情景";
  }
  return "";
}
