import type { OmitApiFields } from "@/lib/contractFields";
import { isLocalDay } from "@/lib/decisionSource";
import type { components } from "@pgc-ai/api-contract";
import type { PlanRecord, Quoted } from "./planModel";

type Schema = components["schemas"];

export type Account = "actual" | "paper";
const tradeTabs = [
  "plan", "positions", "fills", "review", "mistakes", "success", "risk", "history", "reports",
] as const;
export type TradeTab = (typeof tradeTabs)[number];
export type LedgerSection = "plan" | "positions" | "fills" | "insights";

export function initialTradeTab(requested: string | null): TradeTab {
  if (!requested || requested === "plan" || requested === "plans") return "plan";
  if (requested === "insights") return "review";
  return tradeTabs.find((key) => key === requested) ?? "plan";
}

export function ledgerSection(tab: TradeTab): LedgerSection {
  if (tab === "plan" || tab === "positions") return tab;
  return tab === "fills" || tab === "mistakes" || tab === "success" ? "fills" : "insights";
}

export type Stock = { symbol: string; name: string };
export type Direction = "buy" | "sell";
export type CaseRef = Schema["TradeCaseRef"];
export type CaseSnapshot = Stock & {
  at: string;
  side: Direction;
  reviewed_at?: string | null;
  lesson?: string | null;
  note?: string | null;
  mistake?: keyof typeof mistakeLabels | "" | null;
  success?: boolean | null;
};
// Review metadata and plan snapshots vary across historical ledger versions.
export type Fill = Pick<
  Schema["JournalFill"],
  "symbol" | "name" | "seq" | "at" | "price" | "quantity" | "fee" | "reason" | "realized" | "note" | "lesson"
> & {
  case_ref?: CaseRef | null;
  case_snapshot?: CaseSnapshot | null;
  book_id?: string;
  review_seq?: number;
  reviewed_at?: string;
  review_history?: FillReview[];
  batch?: string;
  source_row?: number;
  side: Direction;
  plan: string;
  holding_seq?: number;
  position_after?: number;
  brought_forward?: boolean;
  plan_snapshot?: (Pick<Plan, "source" | "goal"> & Partial<Plan> & { recorded_at?: string }) | null;
  plan_version?: string;
  thesis?: keyof typeof thesisLabels | "";
  success?: boolean;
  mistake: keyof typeof mistakeLabels | "";
  discipline: "planned" | "adapted" | "unplanned" | "";
};
export type FillReview = Pick<
  Fill,
  | "case_ref"
  | "case_snapshot"
  | "review_seq"
  | "reviewed_at"
  | "discipline"
  | "lesson"
  | "thesis"
  | "mistake"
  | "note"
  | "success"
>;
export type DisciplineCheck = {
  unavailable?: boolean;
  findings?: { symbol: string; message: string; rule_type: string }[];
  new?: { event_id: string; interrupt: boolean; message: string; sound: boolean; desktop: boolean }[];
};
export type Daily = OmitApiFields<Schema["DayReview"], "versions">;
export type DailyVersion = Daily & { review_seq: number; reviewed_at: string };
export type DailyRecord = Daily & { review_seq?: number; reviewed_at?: string; versions?: DailyVersion[] };
type PositionDetails = "since" | "book_ids" | "brought_forward" | "factor_day" | "industry";
export type Position = Omit<Schema["Holding"], PositionDetails> &
  Partial<Pick<Schema["Holding"], PositionDetails>>;
export type ReconcileEvent = Schema["Reconciliation"]["event"];
export type Posting = Exclude<ReconcileEvent, { category: "cancel" }> & {
  seq: number;
  book_id: string;
  name: string;
  holding_seq?: number;
  cost?: number;
};
type StoredJournal = Schema["TradeJournal"];
export type Journal = Pick<
  StoredJournal,
  "revision" | "as_of" | "cost" | "realized" | "unrealized" | "fees_missing"
> &
  Partial<Pick<StoredJournal, "cash_income" | "book_id">> & {
    adjustments?: Posting[];
    account: Account;
    discipline_check?: DisciplineCheck;
    fills: Fill[];
    plans: Plan[];
    daily: Record<string, DailyRecord>;
    positions: Position[];
  };
export type NewFill = Pick<
  Fill,
  "symbol" | "name" | "at" | "side" | "price" | "quantity" | "fee" | "reason" | "plan" | "plan_version"
> & { kind: "fill" };
export type Change =
  | NewFill
  | { kind: "void"; seq: number }
  | ({ kind: "daily" } & Daily)
  | ({ kind: "review" } & Pick<
      Fill,
      "seq" | "note" | "discipline" | "mistake" | "lesson" | "thesis" | "success" | "case_ref"
    >);
export type Save = (change: Change) => Promise<boolean>;

export type EntryRef = Schema["EntryReference"];
export type Plan = Pick<
  Schema["JournalPlan"],
  | "symbol"
  | "name"
  | "id"
  | "source"
  | "status"
  | "goal"
  | "low"
  | "high"
  | "stop"
  | "target"
  | "version"
  | "saved_at"
> & {
  selection?: import("@/lib/decisionSource").SavedSelection;
  linked?: number;
  bound_to?: string;
  shared_entries?: EntryRef[];
  book?: PlanRecord;
  quote?: Quoted | null;
};

export function collectPlans(plans: Plan[], fills: Fill[] = []): Plan[] {
  const byId = new Map(plans.map((p) => [p.id, p]));
  const totals = new Map<string, { buys: number; sells: number; count: number }>();
  for (const fill of fills) {
    const plan = byId.get(fill.plan);
    // A reused slot can represent a completely different decision for the same symbol.
    if (!plan || plan.symbol !== fill.symbol || !plan.version || fill.plan_version !== plan.version) continue;
    const n = totals.get(plan.id) ?? { buys: 0, sells: 0, count: 0 };
    n[fill.side === "buy" ? "buys" : "sells"] += fill.quantity;
    n.count++;
    totals.set(plan.id, n);
  }
  return plans.map((p) => {
    const n = totals.get(p.id);
    if (!n) return p;
    const status = n.buys === n.sells ? "关联已平仓" : n.buys > n.sells ? "已记买入" : "已记卖出";
    return { ...p, status, linked: n.count };
  });
}

export function recordPlanHref(plan: Plan) {
  const [source, id] = plan.id.split(":");
  const key = source === "book" ? "plan" : source === "pool" ? "pool_id" : "slot";
  return "/trade?" + new URLSearchParams({ record: plan.symbol, [key]: id, version: plan.version });
}

export function requestedPlan(plans: Plan[], params: Pick<URLSearchParams, "get">) {
  const pool = params.get("pool_id");
  const slot = params.get("slot");
  const book = params.get("plan");
  if ([pool, slot, book].filter((k) => k != null).length > 1) return undefined;
  const id =
    book != null ? "book:" + book : pool !== null ? "pool:" + pool : slot !== null ? "slot:" + slot : null;
  const version = params.get("version");
  const matches = plans.filter(
    (p) =>
      p.symbol === params.get("record") &&
      (!id || p.id === id || (version == null && p.shared_entries?.some((e) => e.id === id))) &&
      (version == null || (!!id && p.version === version))
  );
  return matches.length === 1 ? matches[0] : undefined;
}

export const thesisLabels = {
  valid: "原判断仍成立",
  changed: "依据有变",
  invalid: "原判断已失效",
  unclear: "证据不足",
} as const;

export function reviewed(fill: Fill) {
  return Boolean(
    fill.discipline ||
      fill.note ||
      fill.lesson ||
      fill.mistake ||
      fill.thesis ||
      fill.success ||
      fill.case_ref
  );
}

// The journal stores Shanghai wall time. Send only the instrument and session, never the fill.
export function tradeReplayHref({ symbol, at }: Pick<Fill, "symbol" | "at">) {
  if (!symbol || !/^\d{6}\.(?:SH|SZ|BJ)$/.test(symbol)) return null;
  if (!/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?$/.test(at)) return null;
  if (!isLocalDay(at.slice(0, 10))) return null;
  return "/?" + new URLSearchParams({ symbol });
}

export function tradeTime(date = new Date()) {
  return new Date(date.getTime() + 8 * 3600_000).toISOString().slice(0, 16);
}

export function amount(value: number | null, hidden = false, digits = 2) {
  if (value == null || !Number.isFinite(value)) return "—";
  return hidden
    ? "••••"
    : (Math.abs(value) < 0.5 * 10 ** -digits ? 0 : value).toLocaleString("zh-CN", {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      });
}
export function changeTone(value?: number | null) {
  return !value ? "text-ink1" : value > 0 ? "text-up" : "text-down";
}
export const disciplineLabels = {
  planned: "按计划执行",
  adapted: "依据新信息调整",
  unplanned: "计划外操作",
} as const;
export const labels = { actual: "真实记录", paper: "模拟组合" } as const;
export const mistakeLabels = {
  timing: "时机判断",
  size: "仓位管理",
  exit: "退出执行",
  emotion: "情绪影响",
  other: "其他偏差",
} as const;
