import { calendarState, nextSession } from "@/lib/domesticSession";
import { fmtPrice } from "@/lib/formatters";
import { observedAmount } from "@/lib/klineHelpers";
import type { UniversalKlineBar, UniversalKlineResponse } from "@/types/market";

type Observation = { time: string; close?: number; referenceRatio?: number | null };

const usable = (value?: number | null): value is number =>
  value != null && Number.isFinite(value) && value > 0;

function window(rows: Observation[], end: number, count: number) {
  if (end < count - 1 || end >= rows.length || count < 1) return null;
  const sample = rows.slice(end - count + 1, end + 1);
  if (
    sample.some(
      (row, i) =>
        !usable(row.close) ||
        calendarState(row.time) !== "trading" ||
        (i > 0 && nextSession(sample[i - 1].time) !== row.time)
    )
  )
    return null;
  return sample;
}

/** The denominator on each trading day is its recorded reference price, including ex-rights days. */
export function changeThrough(rows: Observation[], end: number, count = 5) {
  const sample = window(rows, end, count);
  if (!sample) return null;
  let factor = 1;
  for (const row of sample) {
    if (!usable(row.referenceRatio)) return null;
    factor *= row.referenceRatio;
  }
  const change = (factor - 1) * 100;
  return factor > 0 && Number.isFinite(change) ? change : null;
}

export function movementAfter(rows: Observation[], anchor: number, period: number, lastVisible: number) {
  if (anchor < 0 || anchor + period > lastVisible) return null;
  if (!window(rows, anchor + period, period + 1)) return null;
  return changeThrough(rows, anchor + period, period);
}

export function dailyEvidence(bars: UniversalKlineBar[]) {
  const recent = bars.slice(-20).map((b) => ({
    time: b.iso.slice(0, 10),
    close: b.hasTrades ? b.c : undefined,
    referenceRatio: b.referenceRatio,
  }));
  const index = recent.length - 1;
  const last = recent[index];
  const average = bars.at(-1)?.ma20;
  const ma = usable(average) && window(recent, index, 20) ? average : null;
  const gap = ma && usable(last?.close) ? (last.close / ma - 1) * 100 : null;
  return {
    ma,
    gap: gap != null && Number.isFinite(gap) ? gap : null,
    momentum: changeThrough(recent, index),
  };
}

export function researchBar(data: UniversalKlineResponse | null) {
  const bar = data?.bars.at(-1);
  if (
    !data ||
    data.period !== "day" ||
    data.data_origin === "unavailable" ||
    !bar?.hasTrades ||
    !usable(bar.c)
  )
    return;
  const day = bar.iso.slice(0, 10);
  if ((data.latest_trade_date && data.latest_trade_date !== day) || calendarState(day) !== "trading") return;
  return bar;
}

export function dailyOrigin(data: UniversalKlineResponse) {
  if (data.data_origin === "cached") return "缓存快照";
  if (data.data_origin === "live") return data.is_closed_final ? "已收盘" : "盘中快照";
  return data.bars.length ? "历史记录" : "暂无行情";
}

export function quoteEvidence(data: UniversalKlineResponse | null) {
  const bar = researchBar(data);
  if (!data || !bar) return "";
  const basis = data.adj_applied ? "前复权" : "未复权";
  const turnover = observedAmount(bar);
  const amount = turnover != null && turnover > 0 ? "，成交额 " + fmtPrice(turnover) + " 亿" : "";
  const { ma: average } = dailyEvidence(data.bars);
  const ma = average ? "，20 日均线 " + fmtPrice(average) : "";
  return (
    data.name +
    " " +
    data.code +
    " · " +
    bar.iso.slice(0, 10) +
    " 日线（" +
    basis +
    " · " +
    dailyOrigin(data) +
    "），价格 " +
    fmtPrice(bar.c) +
    amount +
    ma
  );
}
