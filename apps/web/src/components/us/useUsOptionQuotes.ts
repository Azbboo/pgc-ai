"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";
import { usApi } from "@/lib/usApi";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { availableDates, matchingChain } from "./usSession";
import { useQuoteClock } from "./useQuoteClock";
import { useUsDay } from "./useUsDay";
import { resolveExpiry, latestQuote, aged } from "./usMarketState";

// Keep contract data keyed by symbol AND expiration so a late response can never
// put another ticker's contracts, price lines or trading actions on the screen.
export function useUsOptionQuotes() {
  const symbol = useTerminalStore((s) => s.usSelectedSymbol);
  const period = useTerminalStore((s) => s.usKlinePeriod);
  const selected = useTerminalStore((s) => s.usSelectedExpiration);
  const cycle = useTerminalStore((s) => s.usCycleFilter);
  const setExpiration = useTerminalStore((s) => s.setUsSelectedExpiration);
  const setContract = useTerminalStore((s) => s.setUsSelectedContract);
  const contract = useTerminalStore((s) => s.usSelectedContract);
  const pending = useTerminalStore((s) => s.usPendingContract);
  const setUsUniverse = useTerminalStore((s) => s.setUsUniverse);
  const liveTick = useRealtimeTickStore((s) => s.usTicks[symbol]);
  const now = useQuoteClock();

  const universe = useQuery({
    queryKey: ["us", "universe"],
    queryFn: () => usApi.universe(),
  });
  useEffect(() => {
    if (universe.data) setUsUniverse(universe.data);
  }, [universe.data, setUsUniverse]);

  const allowed = universe.data?.some((row) => row.symbol === symbol && row.enabled !== false) ?? false;
  const quote = useQuery({
    enabled: allowed,
    queryKey: ["us", "quote", symbol, period],
    queryFn: () => usApi.quote(symbol, period, 120),
  });
  const dates = useQuery({
    enabled: allowed,
    queryKey: ["us", "expirations", symbol],
    queryFn: () => usApi.expirations(symbol),
  });
  const day = useUsDay();
  const expirations = useMemo(
    () => availableDates(allowed && dates.data?.underlying === symbol ? dates.data.expirations : [], day),
    [dates.data, symbol, day, allowed]
  );
  const expiration = resolveExpiry(expirations, cycle, selected);
  useEffect(() => {
    if (!dates.isPending && selected !== (expiration ?? null)) setExpiration(expiration ?? null);
  }, [dates.isPending, expiration, setExpiration, selected]);

  useEffect(() => {
    if (
      contract &&
      !dates.isPending &&
      (contract.underlying !== symbol || contract.expiration !== expiration)
    ) {
      setContract(null);
    }
  }, [contract, dates.isPending, expiration, setContract, symbol]);

  const enabled = !!expiration;
  const chain = useQuery({
    queryKey: ["us", "chain", symbol, expiration],
    queryFn: () => usApi.chain(symbol, expiration),
    enabled,
  });
  const fingerprint = chain.data?.snapshot_id;
  const walls = useQuery({
    queryKey: ["us", "structure", symbol, expiration, fingerprint],
    queryFn: () => usApi.structure(symbol, expiration),
    enabled: enabled && !!fingerprint,
  });

  const validChain = useMemo(() => {
    const item = matchingChain(chain.data, symbol, expiration);
    return item ? aged(item, Date.parse(item.as_of || ""), now) : null;
  }, [chain.data, symbol, expiration, now]);
  const bundle = allowed && quote.data?.symbol === symbol ? quote.data : undefined;
  const { tick, price } = latestQuote(symbol, bundle, allowed ? liveTick : undefined, now);
  const aligned = !!validChain?.snapshot_id && validChain.snapshot_id === walls.data?.snapshot_id;
  useEffect(() => {
    const id = contract?.occ_symbol || pending;
    if (id && !chain.isPending && validChain) {
      const current = useTerminalStore.getState();
      if (
        current.usSelectedSymbol !== symbol ||
        current.usSelectedExpiration !== expiration ||
        current.usPendingContract !== pending ||
        current.usSelectedContract !== contract
      )
        return;
      const fresh = validChain.contracts.find(
        (row) => row.occ_symbol === id && row.underlying === symbol && row.expiration === expiration
      );
      if (pending || fresh !== contract) setContract(fresh ?? null);
    }
  }, [validChain, chain.isPending, contract, pending, symbol, expiration, setContract]);

  return {
    universe,
    expirations,
    liveTick: tick,
    quote: price,
    bundle,
    chain: validChain,
    mismatch: !!validChain && !!walls.data && !aligned,
    structure:
      enabled &&
      aligned &&
      walls.data?.underlying === symbol &&
      walls.data.source_mode !== "unavailable" &&
      (!walls.data.expiration || walls.data.expiration === expiration)
        ? aged(walls.data, Date.parse(walls.data.as_of || ""), now)
        : null,
    allowed,
    loadingQuote: universe.isPending || (allowed && quote.isPending),
    loadingChain: universe.isPending || (allowed && dates.isPending) || (enabled && chain.isPending),
    refreshing: [quote, dates, chain, walls].some((query) => query.isFetching),
    refresh: () => {
      if (!allowed) {
        void universe.refetch();
        return;
      }
      void quote.refetch();
      void dates.refetch();
      if (enabled) {
        void chain.refetch();
        if (fingerprint) void walls.refetch();
      }
    },
  };
}
