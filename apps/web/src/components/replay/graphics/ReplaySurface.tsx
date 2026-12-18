"use client";

import { isLightTheme } from "@/lib/themeRegistry";
import { useMemo } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { ReplaySurfaceProps } from "../model";
import { RankTracks } from "./RankTracks";
import { CandlePlot } from "./CandlePlot";
import { DuoPlot } from "./DuoPlot";
import { comparisonRows, dailyRows } from "./series";
import s from "./graphics.module.css";

export function ReplaySurface(props: ReplaySurfaceProps) {
  const { dates, index, stocks, selected, mode, peer, span, averages, marks, onSeek, playing } = props;
  const light = useTerminalStore(state => isLightTheme(state.opticTheme));
  const stock = stocks.find(item => item.symbol === selected);
  const other = stocks.find(item => item.symbol === peer);
  const candles = useMemo(() => mode === "stock" && stock ? dailyRows(stock, dates, index) : [],
    [mode, stock, dates, index]);
  const pair = useMemo(() => mode === "duo" && stock && other ? comparisonRows(stock, other, dates, index, span) : [],
    [mode, stock, other, dates, index, span]);

  if (!stock || !dates[index]) return <div className={s.empty}>请先选择股票和回放日期。</div>;
  if (mode === "rank") return <RankTracks {...props} light={light} />;
  if (mode === "stock") {
    return candles.some(row => row.candle)
      ? <CandlePlot rows={candles} name={stock.name} onSeek={onSeek} averages={averages} marks={marks} playing={playing} />
      : <div className={s.empty}>截至这一天还没有完整日线，试试向后播放或切换股票。</div>;
  }
  if (!other || stock.symbol === other.symbol) {
    return <div className={s.empty}>请从观察池选择另一只股票进行对照。</div>;
  }
  return pair.length
    ? <DuoPlot rows={pair} stocks={[stock, other]} onSeek={onSeek} light={light} playing={playing} />
    : <div className={s.empty}>这段时间缺少可比收盘价，请缩短区间或换一组股票。</div>;
}
