import { useLayoutEffect, useRef } from "react";
import { fmtPrice } from "@/lib/formatters";
import { formatKlineStatusBadge, observedAmount, periodWords } from "@/lib/klineHelpers";
import type { UniversalKlineBar, UniversalKlineResponse } from "@/types/terminal";
import styles from "./ChartDesk.module.css";

function amountText(bar: UniversalKlineBar) {
  const value = observedAmount(bar);
  return value != null ? `${fmtPrice(value)}亿` : "--";
}

export function ChartLegend({
  data,
  hover,
  showMA,
  failed,
  onMeasure,
}: {
  data: UniversalKlineResponse;
  hover: UniversalKlineBar | null;
  showMA: boolean;
  failed: boolean;
  onMeasure?: (height: number) => void;
}) {
  const legend = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const node = legend.current;
    if (!onMeasure || !node) return;
    // The readout can wrap as prices, zoom or the user's type size change.
    const measure = () => onMeasure(node.offsetHeight + 10);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [onMeasure]);
  const status = formatKlineStatusBadge(data, failed);
  const shortStatus = status.text
    .replace("缓存快照", "缓存")
    .replace("离线行情", "离线")
    .replace("盘中快照", "盘中")
    .replace("已收盘", "收盘")
    .replace(" · ", " ");
  const { unit } = periodWords(data.period);
  const bar = hover ?? data.bars.at(-1);
  if (!bar) return null;
  const candles = [
    ["开", bar.o],
    ["高", bar.h],
    ["低", bar.l],
    ["收", bar.c],
  ] as const;
  const averages = [
    [5, bar.ma5, "text-optic"],
    [10, bar.ma10, "text-gold"],
    [20, bar.ma20, "text-purpleWarn"],
    [60, bar.ma60, "text-ink2"],
  ] as const;
  return (
    <div ref={legend} className={`${styles.legend} font-mono-num`} data-overlay={!!onMeasure} data-hover={Boolean(hover)}>
      {hover || !showMA ? (
        <>
          <time className={`text-ink2 ${styles.candleDate}`} title={bar.iso}>
            <span className={styles.year}>{bar.iso.slice(0, 5)}</span>
            {bar.iso.slice(5, 10)}
          </time>
          {candles.map(([key, value]) => (
            <span key={key} className="text-ink2">
              {key}
              <b className="font-mono-num text-ink1">{fmtPrice(value)}</b>
            </span>
          ))}
          <div className={`text-ink2 ${styles.medium}`}>
            成交额 <b className="font-mono-num text-ink1">{amountText(bar)}</b>
          </div>
        </>
      ) : (
        averages.map(([period, value, tone]) => (
          <span key={period} className={tone} data-period={period}>
            <span>
              {period}
              {unit}
              <span className={styles.lineSuffix}>线</span>
            </span>
            <b className="font-mono-num">{value > 0 ? fmtPrice(value) : "--"}</b>
          </span>
        ))
      )}
      {!hover && (
        <time
          className={`${styles.status} ${status.tone === "warn" ? "text-gold" : "text-ink2"}`}
          title={data.latest_trade_date ?? bar.iso}
        >
          <span className={styles.fullStatus}>{status.text}</span>
          <span className={styles.shortStatus}>{shortStatus}</span>
        </time>
      )}
    </div>
  );
}

export function IndicatorLegend({ bar, volume }: { bar?: UniversalKlineBar; volume: boolean }) {
  if (!bar) return null;
  return (
    <div className={styles.readout}>
      {volume ? (
        <span>
          成交额 <b className="font-mono-num font-medium text-ink1">{amountText(bar)}</b>
        </span>
      ) : (
        <span className="font-mono-num flex items-center gap-3">
          <span>动能柱 {fmtPrice(bar.macd)}</span>
          <span className="text-optic">快线 {fmtPrice(bar.dif)}</span>
          <span data-chan-readout className="text-gold">慢线 {fmtPrice(bar.dea)}</span>
        </span>
      )}
    </div>
  );
}
