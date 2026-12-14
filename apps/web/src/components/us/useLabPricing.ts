"use client";

import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo, useState } from "react";
import { useSheetField } from "@/hooks/useSheetField";
import { usApi } from "@/lib/usApi";
import { availableDates, easternStamp, matchingChain } from "./usSession";
import { useUsDay } from "./useUsDay";
import { useQuoteClock } from "./useQuoteClock";
import { aged, latestQuote, marketStatus } from "./usMarketState";

export function useLabPricing(underlying: string, initialExpiration?: string | null) {
  const day = useUsDay();
  const now = useQuoteClock();
  const universe = useQuery({ queryKey: ["us", "universe"], queryFn: () => usApi.universe() });
  const allowed =
    universe.data?.some((item) => item.symbol === underlying && item.enabled !== false) ?? false;
  const [selection, setSelection] = useState(() => ({ underlying, date: initialExpiration || "" }));
  const [scenario, setScenario] = useSheetField("us/spot/" + underlying, { underlying, price: 0 });
  const quotes = useQuery({
    enabled: allowed,
    queryKey: ["us", "quote", underlying, "day"],
    queryFn: () => usApi.quote(underlying, "day", 120),
  });
  const dates = useQuery({
    enabled: allowed,
    queryKey: ["us", "expirations", underlying],
    queryFn: () => usApi.expirations(underlying),
  });
  const expirations = useMemo(
    () => availableDates(allowed && dates.data?.underlying === underlying ? dates.data.expirations : [], day),
    [allowed, dates.data, underlying, day]
  );
  const selectedDate = selection.underlying === underlying ? selection.date : "";
  const activeExpiration =
    expirations.find((e) => e.expiration === selectedDate)?.expiration ??
    expirations[0]?.expiration ??
    selectedDate;
  const contracts = useQuery({
    queryKey: ["us", "chain", underlying, activeExpiration],
    queryFn: () => usApi.chain(underlying, activeExpiration),
    enabled: expirations.length > 0,
  });
  const chain = useMemo(() => {
    const item = matchingChain(contracts.data, underlying, expirations.length ? activeExpiration : undefined);
    return item ? aged(item, Date.parse(item.as_of || ""), now) : null;
  }, [contracts.data, underlying, expirations.length, activeExpiration, now]);
  const quote = allowed ? latestQuote(underlying, quotes.data, undefined, now).price : null;
  const source = chain && Number.isFinite(chain.spot_price) && chain.spot_price > 0 ? chain : quote;
  const scenarioSpot = scenario.underlying === underlying ? scenario.price : 0;

  const setActiveExpiration = useCallback(
    (date: string, symbol = underlying) => setSelection({ underlying: symbol, date }),
    [underlying]
  );
  const timestamp = source
    ? easternStamp("spot_price" in source ? source.as_of : source.timestamp_et) || source.trade_date
    : "";
  return {
    day,
    baseSpot: source ? ("spot_price" in source ? source.spot_price : source.price) : scenarioSpot,
    label: source ? [marketStatus(source), timestamp ? `美东 ${timestamp}` : "时间待核"].join(" · ") : null,
    setScenario: (price: number) => setScenario({ underlying, price }),
    expirations,
    activeExpiration,
    setActiveExpiration,
    chain,
    universe,
    restricted: !universe.isPending && !allowed,
    loading:
      universe.isPending ||
      (allowed && (dates.isPending || (expirations.length > 0 && contracts.isPending) || quotes.isPending)),
  };
}
