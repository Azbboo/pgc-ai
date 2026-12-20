"use client";

import { useCallback, useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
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
export function useChanSync(
  mismatch: boolean, error: boolean, refetch: () => Promise<unknown>, symbol: Key[2],
  period: Key[3], range: Key[4], adjust: Key[5], count: number, latest?: string, adjusted?: boolean
) {
  const owner = useAuthStore(s => s.authUser?.user_id ?? null);
  const client = useQueryClient();
  const identity = JSON.stringify([owner, symbol, period, range, adjust, count, latest, adjusted]);
  const [failed, setFailed] = useState("");
  const [cycle, setCycle] = useState(0);
  const read = useCallback(() => Promise.allSettled([
    refetch(),
    client.refetchQueries({ queryKey: chartQuoteKey(owner, symbol, period, range, adjust), exact: true, type: "active" }),
  ]), [client, owner, symbol, period, range, adjust, refetch]);
  useEffect(() => {
    setFailed("");
    if (mismatch) return scheduleChanSync(read, () => setFailed(identity));
  }, [identity, mismatch, read, cycle]);

  if (!(mismatch ? failed === identity : error)) return;
  return () => {
    setCycle(n => n + 1);
    void read();
  };
}
