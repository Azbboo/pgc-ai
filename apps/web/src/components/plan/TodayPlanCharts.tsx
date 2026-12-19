import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { onAuctionRevision } from "@/lib/auctionUpdates";
import { AuctionIntradayTickChart, AuctionMultiDayHistoryChart } from "@/components/screener/AuctionCharts";
import { ProKlineChart } from "@/components/workstation/ProKlineChart";
import { MinuteChart } from "@/components/workstation/MinuteChart";
import { ChartLegend } from "@/components/workstation/ChartLegend";
import { useChartQuote } from "@/components/workstation/useChartQuote";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { UniversalKlineBar } from "@/types/terminal";
import { number, type Item, type Levels } from "./model";
import css from "./Plan.module.css";

const periods = [["day", "日 K"], ["intraday", "分时"], ["week", "周 K"]] as const;

export function PlanChart({ symbol, values, dirty, asOfDay }: {
  symbol: string; values: Levels; dirty: boolean; asOfDay?: string;
}) {
  const [period, change] = useState<typeof periods[number][0]>("day");
  const [hover, setHover] = useState<UniversalKlineBar | null>(null);
  const theme = useTerminalStore((s) => s.opticTheme);
  const { data, failed, busy, reload } = useChartQuote(symbol, period, asOfDay && period !== "intraday" ? "all" : "1y", true, asOfDay);
  const { low, high, stop, target } = values;
  const levels = useMemo(() => ({
    low: low ?? undefined, high: high ?? undefined, stop: stop ?? undefined, target: target ?? undefined,
  }), [low, high, stop, target]);
  const available = data && !data.adj_applied;
  return (
    <section className={css.chart} aria-label="预案战术图">
      <div className={css.periods}>
        {periods.map(([id, label]) => <button key={id} aria-pressed={period === id}
          onClick={() => { change(id); setHover(null); }}>{label}</button>)}
        {asOfDay && <span>回看截至 {asOfDay}</span>}
        <span>{dirty ? "未保存" : "不复权"}</span>
        <span data-level="low">观察 {number(low)}–{number(high)}</span>
        <span data-tone="fall">防守 {number(stop)}</span>
        <span data-tone="rise">目标 {number(target)}</span>
      </div>
      {asOfDay && period === "intraday" && !busy && !failed && !data?.intraday_available
        ? <p className={css.empty}>历史回看无该日实时分时</p>
        : !available || (period !== "intraday" && !data.bars.length)
        ? <p className={css.empty}>{busy ? "正在读取行情…" : <>
          {failed ? "暂时无法读取行情" : "暂无可核对的不复权行情"}　
          <button onClick={() => reload.current()}>重试</button></>}</p>
        : period === "intraday" ? <MinuteChart data={data} levels={levels} onReturn={() => { change("day"); setHover(null); }} />
        : <>
          <ChartLegend data={data} hover={hover} showMA failed={failed} />
          <div className="relative min-h-0 flex-1">
            <ProKlineChart key={period} symbol={symbol} period={period} bars={data.bars}
              prevClose={data.quote.prevClose} chipBins={data.chip_bins} showMA showBoll={false}
              showChip={false} subIndicator="vol" trigPrice={0} stopPrice={0} planLevels={levels}
              pickMode={null} onPickPrice={() => {}} opticTheme={theme} onHoverBar={setHover} />
          </div>
        </>}
    </section>
  );
}

export function AuctionTrack({ row, day }: { row: Item; day: string }) {
  const { symbol } = row;
  const { data, isError, isLoading, refetch } = useQuery({
    queryKey: ["today-auction-track", symbol, day],
    queryFn: async () => {
      const history = await callAuctionApi.getStockAuctionHistory(symbol, { trade_date: day, days: 10 });
      if (history.symbol.toUpperCase() !== symbol || history.trade_date !== day) throw Error("竞价日期或股票不符");
      return history;
    },
    retry: false,
    staleTime: 15_000,
  });
  useEffect(() => onAuctionRevision(day, () => { void refetch(); }), [day, refetch]);
  return (
    <section className={css.track} aria-label="竞价轨迹">
      <div className={css.trajectory}>
        <strong>{row.tail_label || "尾段待核对"}</strong>
        <span>{row.tail_summary || data?.pattern_tag || "尚无尾段轨迹"}</span>
      </div>
      {isError ? <button onClick={() => refetch()}>竞价轨迹暂不可用，点击重试</button>
        : isLoading ? <p>正在读取竞价轨迹…</p> : <>
          <h3>{day}　09:15–09:25 撮合涨幅与未匹配量</h3>
          {data?.ticks.length ? <AuctionIntradayTickChart ticks={data.ticks} />
            : <p>该日暂无逐笔竞价记录，可核对下方近 10 日历史走势。</p>}
          <h3>近 10 日竞价与竞后表现</h3>
          <AuctionMultiDayHistoryChart series={data?.daily_series ?? []} />
        </>}
    </section>
  );
}
