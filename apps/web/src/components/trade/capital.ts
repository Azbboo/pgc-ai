import type { components } from "@pgc-ai/api-contract";
type Schema = components["schemas"];

export type Market = "CN_A" | "US";
type Denomination = { currency: "CNY" | "USD" };
export type Book = Schema["Portfolio"] & Denomination & { market: Market };
export type Capital = Omit<Schema["PortfolioCatalog"], "books"> & { books: Book[] };
export type Exposure = Schema["PortfolioItem"];
export type Summary = Omit<Schema["PortfolioSummary"], "books" | "currencies"> & {
  books: (Schema["PortfolioBalance"] & Book)[];
  currencies: (Schema["CurrencyBalance"] & Denomination)[];
};

export function initialBook(raw: string | null) {
  return raw && /^[a-f0-9]{32}$/.test(raw) ? raw : "main";
}
export function bookTitle(b?: Book) {
  return b ? b.account_name + " · " + b.portfolio : "账户与组合";
}
export const currency = { USD: "美元", CNY: "人民币" } as const;
export function exposureBySymbol(items: Exposure[]) {
  const all = new Map<string, { symbol: string; cost: number; share: number | null; parts: Exposure[] }>();
  for (const item of items) {
    const row = all.get(item.symbol) ?? {
      symbol: item.symbol,
      cost: 0,
      share: null,
      parts: [] as Exposure[],
    };
    row.cost += item.cost;
    row.parts.push(item);
    all.set(item.symbol, row);
  }
  const total = items.reduce((sum, x) => sum + x.cost, 0);
  for (const row of all.values()) row.share = total > 0 ? (row.cost * 100) / total : null;
  return [...all.values()].sort((a, b) => b.cost - a.cost);
}
