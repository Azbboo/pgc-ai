import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { readPeers } from "@/lib/decisionSource";
import {
  sectorResonanceApi,
  type SectorConstituentItem,
  type SectorLevelKey,
} from "@/lib/sectorResonanceApi";
import { exactDay } from "./discoveryRoute";

/** Keep the comparison separate from loaded/ranked membership, even for a peer on page 20. */
export function usePeers(code: string, level: SectorLevelKey, day: string, items: SectorConstituentItem[]) {
  const params = useSearchParams();
  const restoring =
    params.get("sector") === code &&
    params.get("level") === level &&
    (params.get("day") ?? params.get("observed")) === day;
  const [picked, setPicked] = useState<string[]>(() => (restoring ? readPeers(params.get("peers")) : []));
  const wanted = picked.filter((symbol) => !items.some((s) => s.symbol === symbol));
  const lookup = useQuery({
    queryKey: ["theme", "peers", level, code, day, wanted],
    enabled: !!wanted.length && !!items.length,
    queryFn: () =>
      sectorResonanceApi
        .getMembers(code, { level, trade_date: day, peers: wanted })
        .then((response) => exactDay(response, day)),
    retry: false,
    staleTime: 60000,
  });
  const compared = picked.flatMap(
    (symbol) =>
      items.find((s) => s.symbol === symbol) ?? lookup.data?.items.find((s) => s.symbol === symbol) ?? []
  );
  function pick(symbol: string) {
    setPicked((list) =>
      list.includes(symbol) ? list.filter((s) => s !== symbol) : [...list, symbol].slice(0, 4)
    );
  }
  const ready = !!items.length;
  useEffect(() => {
    if (restoring && ready && window.location.hash === "#theme-stocks") {
      const frame = requestAnimationFrame(() =>
        document.getElementById("theme-stocks")?.scrollIntoView({ block: "start" })
      );
      return () => cancelAnimationFrame(frame);
    }
  }, [restoring, ready]);
  return {
    picked,
    compared,
    pick,
    clear: () => setPicked([]),
    loading: lookup.isFetching,
    incomplete: compared.length < picked.length,
    retry: lookup.isError ? () => void lookup.refetch() : null,
  };
}
