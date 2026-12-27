"use client";

import { useEffect, useMemo, useRef } from "react";
import { skipToken, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { chartQuoteKey, isAshareIntradayWindow } from "@/lib/klineHelpers";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { KlinePeriod, KlineRange, UniversalKlineResponse } from "@/types/terminal";
import { historicalQuote } from "./historicalQuote";
import { positivePrice } from "./tacticalModel";

/** Reuse the chart cache without starting a second quote request for each chat. */
export function useReferencePrice(symbol: string) {
  const live = useRealtimeTickStore((s) => {
    const tick = s.liveTicks[symbol];
    return tick?.symbol === symbol ? tick.price : null;
  });
  const owner = useAuthStore((s) => s.authUser?.user_id ?? null);
  const period = useTerminalStore((s) => s.klinePeriod);
  const adjust = useTerminalStore((s) => s.klineAdjustMode);
  const range = useTerminalStore((s) => s.klineRange);
  const watch = useTerminalStore((s) => s.watchlistItems.find((w) => w.symbol === symbol)?.price);
  const { data } = useQuery<UniversalKlineResponse>({
    queryKey: chartQuoteKey(owner, symbol, period, range, adjust),
    queryFn: skipToken,
  });
  return [live, data?.quote.price, watch].find(positivePrice);
}

/** Share the same dated bars across the chart, its annotations and the copilot. */
export function useChartQuote(symbol: string, period: KlinePeriod, range: KlineRange, unadjusted = false, asOfDay?: string) {
  // Historical as-of views must never apply future ex-dividend/split factors (qfq); force unadjusted raw prices.
  const adjust = useTerminalStore((s) =>
    unadjusted || Boolean(asOfDay) || period === "intraday" ? "none" : s.klineAdjustMode
  );
  const owner = useAuthStore((s) => s.authUser?.user_id ?? null);
  const client = useQueryClient();
  const options = useMemo(() => {
    const key = chartQuoteKey(owner, symbol, period, range, adjust);
    const queryKey = asOfDay ? [...key, "as-of", asOfDay] : key;
    const requested = asOfDay && (period === "week" || period === "month") ? "day" : period;
    const fetchQuote = async (refresh: boolean) => {
      const result = await api.kline(symbol, requested, range, { adjust, refresh: refresh && !asOfDay });
      if (
        result.symbol.toUpperCase() !== symbol.toUpperCase() ||
        result.period !== requested ||
        (result.range && result.range !== range) ||
        (result.adjust_mode && result.adjust_mode !== adjust)
      ) {
        throw new Error("行情与选中股票或周期不符");
      }
      return asOfDay ? historicalQuote(result, period, asOfDay) : result;
    };
    return {
      queryKey,
      queryFn: () => fetchQuote(false),
      manual: () => fetchQuote(true),
      retry: false,
      staleTime: asOfDay ? Infinity : 15_000,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
    };
  }, [symbol, period, range, adjust, owner, asOfDay]);
  const query = useQuery(options);
  const reload = useRef<() => void>(() => {});

  useEffect(() => {
    function load(manual: boolean) {
      // The first observer to refresh updates all matching panes. Skip the others' overlapping ticks.
      void client
        .fetchQuery({
          ...options,
          staleTime: manual ? 0 : 28_000,
          queryFn: manual ? options.manual : options.queryFn,
        })
        .catch(() => {
          /* The shared query exposes the error while retaining the previous bars. */
        });
    }
    reload.current = () => load(true);
    if (asOfDay) return () => { reload.current = () => {}; };
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible" && isAshareIntradayWindow()) load(false);
    }, 30_000);
    return () => {
      reload.current = () => {};
      window.clearInterval(timer);
    };
  }, [client, options, asOfDay]);

  return { data: query.data ?? null, busy: query.isFetching, failed: query.isError, reload };
}
