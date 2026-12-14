import type { components } from "@pgc-ai/api-contract";
export const resultLabels = { met: "符合预期", missed: "偏离预期", mixed: "部分符合", unclear: "暂难判断" };
export const outcomes = {
  trade: "成交平仓",
  expire: "作废到期",
  cash: "现金结算",
  exercise: "行权",
  assigned: "被指派",
};
export const stateLabels = { open: "持仓中", settlement: "待结算", closed: "已平仓" };
type Schema = components["schemas"];

export type Outcome = keyof typeof outcomes;
export type Cash = { quantity: string; price: string; fee: string; iv_pct?: string | null };
export type Opening = Cash & { occ: string; side: "long" | "short"; multiplier: number };
export type Closing = Cash & { leg: number; outcome: Outcome };
export type Repricing = Schema["ExecutionAttribution"];
type Common = { at: string; note: string; spot: string | null };
export type Open = Common & {
  kind: "open";
  symbol: string;
  strategy: string;
  event: string;
  legs: Opening[];
};
export type Close = Common & { kind: "close"; group: number; legs: Closing[] };
type Review = {
  kind: "review";
  group: number;
  result: keyof typeof resultLabels;
  note: string;
  event_impact: string;
};
export type Change = Open | Close | Review | { kind: "void"; target: number };
export type Leg = Opening & {
  leg: number;
  remaining: number;
  expiration: string | null;
  state: keyof typeof stateLabels;
  exits: (Closing & Common & { seq: number; pnl: Repricing })[];
  mark: null | { price?: number; reason?: string; delayed?: boolean; stamp?: string; method?: string };
  unrealized: number | null;
};
export type Group = Omit<Open, "legs"> & {
  group: number;
  state: keyof typeof stateLabels;
  realized: number;
  legs: Leg[];
  reviews: (Review & { seq: number })[];
};
export type Journal = Pick<
  Schema["UsJournal"],
  "book_id" | "revision" | "open_count" | "marked_count" | "settlement_count" | "realized" | "unrealized"
> & {
  currency: "USD";
  groups: Group[];
};
export function postedResult(group: Group) {
  return group.legs.some((leg) => leg.exits.length) ? group.realized : null;
}
export function bookResult(journal: Journal) {
  return journal.groups.some((group) => postedResult(group) != null) ? journal.realized : null;
}
export type Preview = Journal & { receipt: string; change: Change };
export type Draft =
  | { kind: "open"; symbol: string }
  | { kind: "close" | "review"; group: Group }
  | { kind: "void"; target: number; label: string };
export type Line = { key: number; option: boolean };

export function rowsFromForm(draft: Draft, lines: Line[], fields: FormData): Change {
  const field = (id: string) => String(fields.get(id) ?? "").trim();
  const note = field("note");
  if (draft.kind === "void") return { kind: "void", target: draft.target };
  if (draft.kind === "review")
    return {
      kind: "review",
      group: draft.group.group,
      note,
      result: field("result") as Review["result"],
      event_impact: field("event_impact"),
    };
  const clock = { at: field("at"), spot: field("spot") || null, note };
  const cash = (k: number) => ({
    quantity: field("quantity" + k),
    price: field("price" + k),
    fee: field("fee" + k),
    iv_pct: field("iv" + k) || null,
  });
  if (draft.kind === "open")
    return {
      ...clock,
      kind: "open",
      symbol: field("symbol").toUpperCase(),
      strategy: field("strategy"),
      event: field("event"),
      legs: lines.map(({ key: k, option }) => ({
        ...cash(k),
        occ: option ? field("occ" + k).toUpperCase() : "",
        multiplier: option ? Number(field("multiplier" + k)) : 1,
        side: field("side" + k) as Opening["side"],
      })),
    };
  const legs = draft.group.legs
    .filter((l) => l.remaining && fields.has("pick" + l.leg))
    .map((l) => ({
      ...cash(l.leg),
      leg: l.leg,
      outcome: l.occ ? (field("outcome" + l.leg) as Outcome) : ("trade" as const),
    }));
  if (!legs.length) throw new Error("请勾选本次退出的持仓。");
  return { ...clock, kind: "close", group: draft.group.group, legs };
}

export function viewGroups(rows: Group[], filter: string, status: string, date: string) {
  const needle = filter.trim().toUpperCase();
  return rows.filter(
    (g) =>
      (!status || g.state === status) &&
      (!needle ||
        g.symbol.includes(needle) ||
        g.strategy.toUpperCase().includes(needle) ||
        g.legs.some((l) => l.occ.includes(needle))) &&
      (!date || g.at.startsWith(date) || g.legs.some((l) => l.exits.some((e) => e.at.startsWith(date))))
  );
}

export function scopeAttribution(group: Group) {
  const rows = group.legs.flatMap((l) => l.exits.map((e) => ({ ...e, option: !!l.occ })));
  const pnl = (option: boolean) => {
    const selected = rows.filter((r) => r.option === option);
    return selected.length ? selected.reduce((v, r) => v + Math.round(r.pnl.net * 100), 0) / 100 : null;
  };
  return { rows, stock: pnl(false), options: pnl(true), gaps: rows.filter((r) => r.pnl.gap).length };
}
