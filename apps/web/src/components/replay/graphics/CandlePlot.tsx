import { useCallback, useRef } from "react";
import { LineStyle, type IChartApi, type ISeriesApi } from "lightweight-charts";
import type { ThemePalette } from "@/lib/themeColors";
import { continuousMeans, price, shortDate, type DailyRow } from "./series";
import { useReplayChart, type Plot } from "./useReplayChart";
import s from "./graphics.module.css";

function amount(value: number | null) {
  return value == null ? "—" : price(value) + " 亿";
}

function extremes(rows: DailyRow[]) {
  let high: DailyRow | null = null,
    low: DailyRow | null = null,
    peak: DailyRow | null = null;
  for (const row of rows) {
    if (row.candle && row.candle.high >= (high?.candle?.high ?? 0)) high = row;
    if (row.candle && row.candle.low <= (low?.candle?.low ?? Infinity)) low = row;
    if (row.amount && row.amount >= (peak?.amount ?? 0)) peak = row;
  }
  return { high, low, peak };
}

interface Props {
  rows: DailyRow[];
  name: string;
  onSeek: (index: number) => void;
  selected?: number | null;
  averages?: boolean;
  marks?: boolean;
  playing?: boolean;
}

export function CandlePlot({ rows, name, onSeek, averages = true, marks = true, playing, selected }: Props) {
  const overlay = useRef<HTMLDivElement>(null);
  const highText = useRef<HTMLDivElement>(null);
  const lowText = useRef<HTMLDivElement>(null);
  const amountText = useRef<HTMLDivElement>(null);
  const build = useCallback(
    (chart: IChartApi, colors: ThemePalette): Plot<DailyRow> => {
      const { up, down, isLight } = colors;
      const root = overlay.current!;
      const axis = chart.timeScale();
      const candles = chart.addCandlestickSeries({
        upColor: up,
        downColor: down,
        wickUpColor: up,
        wickDownColor: down,
        borderVisible: false,
        priceLineWidth: 1,
        priceLineStyle: LineStyle.Dotted,
      });
      const volume = chart.addHistogramSeries({
        priceScaleId: "amount",
        lastValueVisible: false,
        priceLineVisible: false,
      });
      const lines: ISeriesApi<"Line">[] = [];
      let marksAt = extremes([]);
      let top = 0,
        visible = false;
      function drawMeans(data: DailyRow[]) {
        let index = 0;
        for (const field of ["ma5", "ma10"] as const) {
          const color = field === "ma5" ? (isLight ? "#0076af" : "#38bdf8") : isLight ? "#a46000" : "#f59e0b";
          for (const run of continuousMeans(data, field)) {
            const line =
              lines[index] ??
              chart.addLineSeries({
                lineWidth: 1,
                lastValueVisible: false,
                priceLineVisible: false,
                crosshairMarkerRadius: 2,
              });
            line.applyOptions({ color, pointMarkersVisible: run.length === 1 });
            line.setData(run);
            lines[index++] = line;
          }
        }
        while (lines.length > index) chart.removeSeries(lines.pop()!);
      }

      function mark(el: HTMLDivElement | null, row: DailyRow | null, key: "high" | "low" | "peak") {
        if (!el) return;
        const value = key === "peak" ? row?.amount : row?.candle?.[key];
        const series = key === "peak" ? volume : candles;
        const x = row && axis.timeToCoordinate(row.time);
        const y = value != null ? series.priceToCoordinate(value) : null;
        if (!visible || x == null || y == null) {
          el.hidden = true;
          return;
        }
        el.hidden = false;
        const reverse = x > axis.width() / 2;
        el.dataset.flip = String(reverse);
        const l = Math.min(axis.width() - el.offsetWidth - 3, reverse ? x - el.offsetWidth : x);
        const t = key === "low" ? Math.min(y + 5, top - 17) : Math.max(y - 22, key === "peak" ? top + 25 : 0);
        el.style.transform = `translate(${Math.max(3, l)}px,${Math.round(t)}px)`;
      }
      return {
        padding: 0.55,
        load(data) {
          marksAt = extremes(data);
          const current = !!data.at(-1)?.candle;
          candles.applyOptions({ priceLineVisible: current, lastValueVisible: current });
          candles.setData(data.map(({ time, candle }) => (candle ? { time, ...candle } : { time })));
          candles.setMarkers(
            data.flatMap(({ time, candle, eventMark: m }) =>
              !candle || !m
                ? []
                : [
                    {
                      time,
                      position: "aboveBar" as const,
                      shape: m.selected ? ("arrowDown" as const) : ("circle" as const),
                      text: m.label,
                      color: m.selected
                        ? isLight
                          ? "#a46000"
                          : "#F59E0B"
                        : m.personal
                          ? isLight
                            ? "#784dd4"
                            : "#C084FC"
                          : isLight
                            ? "#0076af"
                            : "#38BDF8",
                      size: m.selected ? 1 : 0.65,
                    },
                  ]
            )
          );
          volume.setData(
            data.map(({ time, amount, candle }) =>
              amount == null
                ? { time }
                : {
                    time,
                    value: amount,
                    color: !candle ? colors.ink2 : candle.close >= candle.open ? up : down,
                  }
            )
          );
          if (averages) drawMeans(data);
        },
        locate(row) {
          if (row.candle) chart.setCrosshairPosition(row.candle.close, row.time, candles);
          else chart.clearCrosshairPosition();
        },
        resize(pane) {
          visible = marks && pane >= 260 && root.clientWidth >= 264;
          const annotation = visible ? 24 : 0;
          const band = Math.round(pane * 0.175);
          top = Math.max(pane * 0.42, pane - band - annotation - 30);
          const upper = Math.round(pane * 0.04) + annotation;
          candles.priceScale().applyOptions({
            scaleMargins: {
              top: upper / pane,
              bottom: Math.min(0.61, (pane - top + annotation + 5) / pane),
            },
          });
          volume
            .priceScale()
            .applyOptions({ scaleMargins: { top: Math.min(0.96, 1 - band / pane), bottom: 0.006 } });
        },
        paint() {
          root.style.setProperty("--turnover-top", Math.round(top) + "px");
          root.style.setProperty("--axis-width", Math.max(0, root.clientWidth - axis.width()) + "px");
          root.style.setProperty("--axis-height", axis.height() + "px");
          mark(highText.current, marksAt.high, "high");
          mark(lowText.current, marksAt.low, "low");
          mark(amountText.current, marksAt.peak, "peak");
        },
      };
    },
    [averages, marks]
  );
  const { hostRef, active } = useReplayChart(rows, onSeek, build, playing, selected);
  const { candle, time } = active;
  const { high, low, peak } = extremes(rows);
  const closing =
    candle && candle.close !== candle.open
      ? candle.close > candle.open
        ? "var(--up)"
        : "var(--down)"
      : undefined;
  return (
    <div className={s.candles}>
      <div className={s.quote}>
        <time dateTime={time}>
          <span>{time.slice(0, 4)}/</span>
          {shortDate(time)}
        </time>
        <span>
          开 <b>{price(candle?.open)}</b>
        </span>
        <span>
          高 <b>{price(candle?.high)}</b>
        </span>
        <span>
          低 <b>{price(candle?.low)}</b>
        </span>
        <span>
          收 <b style={{ color: closing }}>{price(candle?.close)}</b>
        </span>
      </div>
      <div className={s.plot}>
        <div
          ref={hostRef}
          className={s.mount}
          role="group"
          tabIndex={0}
          aria-label={name + "历史日线。方向键选择日期，回车回到当天。"}
        />
        <div ref={overlay} className={s.overlay}>
          <div className={s.axisCover} />
          <div className={s.turnover}>
            <span>
              成交额 <b>{amount(active.amount)}</b>
            </span>
            {averages && (
              <>
                <span className={s.blue}>
                  5日线 <b>{price(active.ma5)}</b>
                </span>
                <span className={s.amber}>
                  10日线 <b>{price(active.ma10)}</b>
                </span>
              </>
            )}
          </div>
          {marks && (
            <>
              <div ref={highText} className={s.mark} hidden>
                最高 <b>{price(high?.candle?.high)}</b>
              </div>
              <div ref={lowText} className={s.mark} hidden>
                最低 <b>{price(low?.candle?.low)}</b>
              </div>
              <div ref={amountText} className={`${s.mark} ${s.amber}`} hidden>
                成交峰值 <b>{amount(peak?.amount ?? null)}</b>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
