"use client";

import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { chartQuoteKey } from "@/lib/klineHelpers";
import { useAuthStore } from "@/stores/useAuthStore";

export function scheduleChanSync(read: () => Promise<unknown>, exhausted: () => void) {
  let cancelled = false;
  let timer: number;
  const attempt = (last: boolean) => {
    timer = window.setTimeout(async () => {
      try {
        await read();
      } catch {
        // A transient transport failure consumes one attempt as well.
      }
      if (cancelled) return;
      if (last) exhausted();
      else attempt(true);
    }, last ? 1200 : 500);
  };
  attempt(false);
  return () => {
    cancelled = true;
    window.clearTimeout(timer);
  };
}

type Key = ReturnType<typeof chartQuoteKey>;
type SyncOptions = {
  mismatch: boolean;
  priceMismatch?: boolean;
  error?: boolean;
  refetch: (options?: { cancelRefetch: boolean }) => Promise<unknown>;
  symbol: Key[2];
  period: Key[3];
  range: Key[4];
  adjust: Key[5];
  count: number;
  latest?: string | null;
  adjusted?: boolean;
  mini?: boolean;
};

export function useChanSync({
  mismatch, priceMismatch, error, refetch, symbol, period, range, adjust, count, latest, adjusted, mini,
}: SyncOptions) {
  const owner = useAuthStore(s => s.authUser?.user_id ?? null);
  const client = useQueryClient();
  const identity = JSON.stringify([owner, symbol, period, range, adjust, count, latest, adjusted]);
  const [failed, setFailed] = useState("");
  const [cycle, setCycle] = useState(0);
  const read = () => {
    const queryKey = mini ? marketQueryKeys.kline(symbol, period, range, adjust)
      : chartQuoteKey(owner, symbol, period, range, adjust);
    const quote = priceMismatch ? client.fetchQuery({
      queryKey, staleTime: 0, retry: false,
      queryFn: async () => {
        const result = await api.kline(symbol, period, range, { refresh: true, adjust });
        if (result.symbol !== symbol || result.period !== period || result.range !== range || result.adjust_mode !== adjust)
          throw new Error("行情口径暂未对齐");
        return result;
      },
    }) : client.refetchQueries({ queryKey, exact: true, type: "active" });
    return Promise.allSettled([refetch({ cancelRefetch: false }), quote]);
  };
  // The mismatch may evolve from a late quote to a different price without
  // changing the request identity. Keep one retry budget across both stages.
  const nextRead = useRef(read);
  useEffect(() => { nextRead.current = read; });
  useEffect(() => {
    setFailed("");
    if (mismatch) return scheduleChanSync(() => nextRead.current(), () => setFailed(identity));
  }, [identity, mismatch, cycle]);

  if (!(mismatch ? failed === identity : error)) return;
  return () => {
    setCycle(n => n + 1);
    void read();
  };
}
