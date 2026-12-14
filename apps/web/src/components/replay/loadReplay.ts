import { request } from "@/lib/httpClient";
import type { parseReplay, ReplayWindow } from "./model";

export type ReplayEntry = NonNullable<ReturnType<typeof parseReplay>>;

export async function loadReplay({ pool, focus, day, cutoff: bounded }: ReplayEntry, signal: AbortSignal) {
  function read(symbols: string[], cutoff: string) {
    const query = new URLSearchParams({ days: "60" });
    if (symbols.length) query.set("symbols", symbols.join(","));
    if (cutoff) query.set("as_of", cutoff);
    return request<ReplayWindow>("/market/replay?" + query, { signal });
  }

  // Keep future dates available to step through an archived exercise. If the requested
  // day has left the recent window, fetch its own window and require an exact match.
  const lockDate = (!pool.length || bounded) && day;
  let series = await read(pool, lockDate || "");
  if (day && !lockDate && series.dates.length && (day < series.dates[0] ||
      (series.dates.length === 60 && series.dates.indexOf(day) < 15))) {
    series = await read(pool, day);
  }
  if (!pool.length && focus && !series.stocks.some(stock => stock.symbol === focus)) {
    const symbols = [focus, ...series.stocks.slice(0, 8).map(item => item.symbol)];
    return read(symbols, series.dates.at(-1) ?? day);
  }
  return series;
}
