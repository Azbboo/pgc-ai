import { copilotReading } from "@/components/workstation/copilotReading";
import type { AgentPickItem } from "@/types/tradingAgent";
import type { UniversalKlineResponse } from "@/types/terminal";

// Intraday decisions must never borrow that day's later closing volume or high/low.
export function observedHistory(
  pick: Pick<AgentPickItem, "trade_date" | "symbol" | "quant_facts">,
  series?: UniversalKlineResponse,
  runKind?: string
) {
  if (
    !series ||
    series.symbol !== pick.symbol ||
    series.adj_applied ||
    !series.bars?.length ||
    !/^\d{4}-\d{2}-\d{2}$/.test(pick.trade_date)
  )
    return null;
  const until = Date.parse(pick.trade_date);
  if (!Number.isFinite(until) || new Date(until).toISOString().slice(0, 10) !== pick.trade_date) return null;
  const full = runKind === "SCHEDULED_POSTMARKET";
  const bars = series.bars.filter(
    (d) =>
      d.iso < pick.trade_date ||
      (full && d.iso === pick.trade_date && Math.abs(Number(pick.quant_facts.price) - d.c) < 0.005)
  );
  const end = bars.at(-1)?.iso;
  if (!end) return null;
  if (
    end === series.latest_trade_date &&
    series.is_closed_final !== true &&
    (!full || end !== pick.trade_date)
  )
    bars.pop();
  const last = bars.at(-1);
  if (!last || bars.length < 2 || !Number.isFinite(Date.parse(last.iso))) return null;
  return copilotReading(pick.symbol, { ...series, bars, latest_trade_date: last.iso, is_closed_final: true });
}
