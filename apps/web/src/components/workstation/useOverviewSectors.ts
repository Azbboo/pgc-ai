import { useQuery } from "@tanstack/react-query";
import { useSheetField } from "@/hooks/useSheetField";
import { sectorResonanceApi } from "@/lib/sectorResonanceApi";
import { isLocalDay } from "@/lib/decisionSource";

export function useOverviewSectors(day?: string) {
  const [selected, select] = useSheetField("overview/sector/" + day, "");
  const query = useQuery({
    queryKey: ["market", "brief", day],
    queryFn: ({ signal }) =>
      sectorResonanceApi.getBoard(
        {
          level: "CONCEPT",
          sort_by: "resonance",
          limit: 20,
          trade_date: day,
        },
        signal
      ),
    enabled: !!day && isLocalDay(day),
    staleTime: 60_000,
    retry: false,
  });
  const data = day && query.data?.trade_date === day ? query.data : null;
  const rows =
    data?.sectors.filter(
      (row) =>
        row.trade_date === day &&
        row.level === data.level &&
        (!row.member_date || row.member_date <= data.trade_date)
    ) ?? [];
  const active = rows.find((row) => row.sector_code === selected) ?? rows[0];
  return { rows, active, select, query };
}
