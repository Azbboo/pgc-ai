export type Market = "CN_A" | "US";
export type Book = {
  market: Market;
  currency: "CNY" | "USD";
  book_id: string;
  account_name: string;
  portfolio: string;
  equity: string | null;
  equity_day: string | null;
};
export type Capital = {
  books: Book[];
  revision: number;
  exchange: { as_of: string; source: string; cny_per_usd: string } | null;
};
export type Exposure = {
  symbol: string;
  name: string;
  industry: string | null;
  cost: number;
  market_value: number | null;
  as_of: string | null;
  cost_pct: number | null;
  equity_pct: number | null;
  factor_day?: string|null;
  delayed?: boolean;
  gap: string;
};
type Totals = {
  realized: number;
  closing_count:number;
  cash_income?: number|null;
  cost: number;
  open_count: number;
  marked_count: number;
  fees_missing: number;
};
export type Summary = {
  books: (Book & Totals & { items: Exposure[]; unrealized: number | null })[];
  currencies: (Totals & Pick<Book, "currency" | "equity_day"> & { equity: number | null; count: number })[];
  converted: { equity: number | null; cost: number; realized: number } | null;
  exchange: Capital["exchange"];
};

export function initialBook(raw: string | null) {
  return raw && /^[a-f0-9]{32}$/.test(raw) ? raw : "main";
}
export function bookTitle(b?: Book) {
  return b ? b.account_name + " · " + b.portfolio : "账户与组合";
}
export const currency = { USD: "美元", CNY: "人民币" } as const;
export function exposureBySymbol(items: Exposure[]) {
  const all = new Map<string, {symbol: string; cost: number; share: number | null; parts: Exposure[]}>();
  for (const item of items) {
    const row = all.get(item.symbol) ?? { symbol: item.symbol, cost: 0, share: null, parts: [] as Exposure[] };
    row.cost += item.cost;
    row.parts.push(item);
    all.set(item.symbol, row);
  }
  const total = items.reduce((sum, x) => sum + x.cost, 0);
  for (const row of all.values()) row.share = total > 0 ? row.cost * 100 / total : null;
  return [...all.values()].sort((a,b) => b.cost - a.cost);
}

