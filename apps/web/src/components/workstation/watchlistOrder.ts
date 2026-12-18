export type QuoteMetric = "price" | "change" | "boards" | "seal" | "strength" | "rank";
export type QuoteOrder = { metric: QuoteMetric; ascending: boolean } | null;

export function nextQuoteOrder(current: QuoteOrder, metric: QuoteMetric): QuoteOrder {
  const initialAscending = metric === "rank";
  if (current?.metric !== metric) return { metric, ascending: initialAscending };
  return current.ascending === initialAscending ? { metric, ascending: !initialAscending } : null;
}

/** A third click restores the feed's own order. Unknown quotes always stay at the end. */
export function orderQuotes<T extends Partial<Record<QuoteMetric, number | null>>>(
  rows: T[],
  order: QuoteOrder
): T[] {
  if (!order) return rows;
  return [...rows].sort((left, right) => {
    const a = left[order.metric];
    const b = right[order.metric];
    if (a == null || !Number.isFinite(a)) return b == null || !Number.isFinite(b) ? 0 : 1;
    if (b == null || !Number.isFinite(b)) return -1;
    return order.ascending ? a - b : b - a;
  });
}

/** Keep the price and change on the same basis, including when only a partial quote arrives. */
export function auctionQuote(item: {
  quote_status?: string;
  cur_price?: number | null;
  cur_pct_chg?: number | null;
  m_price: number;
  auc_pct_chg: number;
}, liveColumns = false) {
  const live = item.quote_status !== "PRE_OPEN" && item.cur_price != null && item.cur_price > 0 &&
    Number.isFinite(item.cur_price) && Number.isFinite(item.cur_pct_chg);
  if (liveColumns && !live) return { live, price: null, change: null };
  return { live, price: live ? item.cur_price : item.m_price, change: live ? item.cur_pct_chg : item.auc_pct_chg };
}
