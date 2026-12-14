import { DEFAULT_QUAD_SYMBOLS } from "./slices/helpers";
import type { TerminalStore } from "./useTerminalStore";

type Charts = Pick<TerminalStore, "activeSymbol" | "compareSymbol" | "quadSymbols" | "chartLayoutMode">;

export function distinctStocks(symbols: string[]) {
  return [...new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean))];
}

export function distinctQuad(symbols: string[], previous: string[] = []) {
  return distinctStocks([...symbols, ...previous, ...DEFAULT_QUAD_SYMBOLS]).slice(0, 4);
}

/** Choosing a stock already in the grid exchanges cells. It never creates duplicates. */
export function replaceCell(quad: string[], index: number, symbol: string) {
  const next = distinctQuad(quad);
  const other = next.indexOf(symbol);
  if (other >= 0) next[other] = next[index];
  next[index] = symbol;
  return next;
}

export function otherStock(primary: string, candidates: string[]) {
  return distinctStocks([...candidates, ...DEFAULT_QUAD_SYMBOLS]).find((s) => s !== primary)!;
}

/** Keep the active symbol visible and swap the two sides in one state update. */
export function focusChart(st: Charts, symbol: string) {
  if (st.chartLayoutMode === "dual" && st.compareSymbol === symbol) {
    return { compareSymbol: otherStock(symbol, [st.activeSymbol, ...st.quadSymbols]) };
  }
  if (st.chartLayoutMode === "quad" && !st.quadSymbols.includes(symbol)) {
    return {
      quadSymbols: replaceCell(st.quadSymbols, Math.max(st.quadSymbols.indexOf(st.activeSymbol), 0), symbol),
    };
  }
  return {};
}
