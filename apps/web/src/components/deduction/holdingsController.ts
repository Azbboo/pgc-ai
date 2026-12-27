import { reviewApi } from "@/lib/reviewApi";
import type {
  HoldingsMode,
  HoldingsScope,
  StockHoldingRankItem,
  TraderHoldingRankItem,
} from "@/types/terminal";

export type HoldingsViewMode = "stocks" | "traders";

export interface HoldingsQueryParams {
  viewMode: HoldingsViewMode;
  days: 10 | 20 | 30;
  scope: HoldingsScope;
  mode: HoldingsMode;
  includeExit: boolean;
  search: string;
}

export interface HoldingsControllerCallbacks {
  onLoading: (loading: boolean) => void;
  onStocks: (actualDays: number, items: StockHoldingRankItem[]) => void;
  onTraders: (actualDays: number, items: TraderHoldingRankItem[]) => void;
  onError: (viewMode: HoldingsViewMode) => void;
}

export const HOLDINGS_SEARCH_DEBOUNCE_MS = 250;

/**
 * Coordinates 250ms search debouncing, single-endpoint fetching per viewMode,
 * immediate search flush on viewMode switch (zero stale empty double-fetch),
 * and full timer + stale-response cleanup on dispose.
 */
export function createHoldingsController(callbacks: HoldingsControllerCallbacks) {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let reqSeq = 0;
  let disposed = false;

  const cancelTimer = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  };

  const runFetch = (params: HoldingsQueryParams) => {
    if (disposed) return;
    const seq = ++reqSeq;
    callbacks.onLoading(true);
    const reqArgs = {
      days: params.days,
      scope: params.scope,
      mode: params.mode,
      includeSuspectedExit: params.includeExit,
      search: params.search.trim(),
      limit: 60,
    };

    const promise =
      params.viewMode === "stocks"
        ? reviewApi.stockHoldingsRanking(reqArgs).then((res) => {
            if (disposed || seq !== reqSeq) return;
            callbacks.onStocks(res.actual_days || 0, res.items || []);
          })
        : reviewApi.traderHoldingsRanking(reqArgs).then((res) => {
            if (disposed || seq !== reqSeq) return;
            callbacks.onTraders(res.actual_days || 0, res.items || []);
          });

    void promise
      .catch(() => {
        if (disposed || seq !== reqSeq) return;
        callbacks.onError(params.viewMode);
      })
      .finally(() => {
        if (disposed || seq !== reqSeq) return;
        callbacks.onLoading(false);
      });
  };

  return {
    /** Immediate fetch (used for initial load and non-search filter/view switches; cancels any pending search timer). */
    fetchNow(params: HoldingsQueryParams) {
      cancelTimer();
      runFetch(params);
    },
    /** Debounced 250ms fetch (used for search input typing). */
    scheduleSearch(params: HoldingsQueryParams) {
      cancelTimer();
      timer = setTimeout(() => {
        timer = null;
        runFetch(params);
      }, HOLDINGS_SEARCH_DEBOUNCE_MS);
    },
    /** Cancel timers and ignore all in-flight responses on unmount. */
    dispose() {
      disposed = true;
      reqSeq += 1;
      cancelTimer();
    },
    hasPendingTimer() {
      return timer !== null;
    },
  };
}
