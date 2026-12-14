import { Fragment, useCallback, useRef } from "react";
import { LineStyle, type IChartApi, type ISeriesApi } from "lightweight-charts";
import type { ThemePalette } from "@/lib/themeColors";
import type { ReplayStock } from "../model";
import { ink, percent, price, shortDate, type ComparisonRow } from "./series";
import { useReplayChart, type Plot } from "./useReplayChart";
import s from "./graphics.module.css";

const lightTints = ["#7252cf", "#0076a8"];
const darkTints = ["#beafff", "#58cafd"];
type Vertex = { x: number; a: number; b: number };

// Split the fill at each line intersection without inserting extra points in the price series.
function paintSpread(
  canvas: HTMLCanvasElement, chart: IChartApi, series: ISeriesApi<"Line">[],
  rows: ComparisonRow[], colors: string[],
) {
  const axis = chart.timeScale();
  const width = axis.width(), height = canvas.parentElement!.clientHeight - axis.height();
  if (width <= 0 || height <= 0) return;
  const density = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * density);
  canvas.height = Math.round(height * density);
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.scale(density, density);
  const fills = colors.map(color => {
    const gradient = ctx.createLinearGradient(0, 0, 0, height);
    gradient.addColorStop(0, color + "42");
    gradient.addColorStop(1, color + "0b");
    return gradient;
  });
  const fill = (p: Vertex, q: Vertex) => {
    ctx.fillStyle = fills[p.a + q.a <= p.b + q.b ? 0 : 1];
    ctx.beginPath();
    ctx.moveTo(p.x, p.a);
    ctx.lineTo(q.x, q.a);
    ctx.lineTo(q.x, q.b);
    ctx.lineTo(p.x, p.b);
    ctx.closePath();
    ctx.fill();
  };
  let p: Vertex | undefined;
  for (const { time, pair } of rows) {
    const x = axis.timeToCoordinate(time);
    const a = series[0].priceToCoordinate(pair[0].value);
    const b = series[1].priceToCoordinate(pair[1].value);
    if (x == null || a == null || b == null) return;
    const q = { x, a, b };
    if (p) {
      const start = p.a - p.b, end = q.a - q.b;
      if (start * end < 0) {
        const ratio = start / (start - end);
        const y = p.a + (q.a - p.a) * ratio;
        const mid = { x: p.x + (q.x - p.x) * ratio, a: y, b: y };
        fill(p, mid);
        fill(mid, q);
      } else fill(p, q);
    }
    p = q;
  }
  if (!p) return;
  for (const [index, y] of [p.a, p.b].entries()) {
    ctx.beginPath();
    ctx.arc(p.x, y, 7, 0, Math.PI * 2);
    ctx.fillStyle = colors[index] + "42";
    ctx.fill();
  }
}

interface Props {
  rows: ComparisonRow[];
  stocks: [ReplayStock, ReplayStock];
  onSeek: (index: number) => void;
  light: boolean;
  playing?: boolean;
}

export function DuoPlot({ rows, stocks, onSeek, light, playing }: Props) {
  const tint = useRef<HTMLCanvasElement>(null);
  const colors = light ? lightTints : darkTints;
  const build = useCallback((chart: IChartApi, theme: ThemePalette): Plot<ComparisonRow> => {
    const lines = colors.map(color => chart.addLineSeries({
      color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false,
      pointMarkersVisible: true, pointMarkersRadius: 2.4, crosshairMarkerRadius: 5,
      priceFormat: { type: "custom", minMove: .01, formatter: (value: number) => Number(value.toFixed(2)) + "%" },
    }));
    lines[0].createPriceLine({
      price: 0, color: theme.zeroLine, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false,
    });
    chart.applyOptions({ crosshair: { horzLine: { visible: false, labelVisible: false } } });
    let data: ComparisonRow[] = [];
    return {
      padding: .24,
      load(next) {
        data = next;
        lines.forEach((line, i) => line.setData(data.map(row => ({ time: row.time, value: row.pair[i].value }))));
      },
      locate(row) {
        chart.setCrosshairPosition(row.pair[0].value, row.time, lines[0]);
      },
      resize(height) {
        lines[0].priceScale().applyOptions({
          scaleMargins: { top: .11, bottom: Math.min(.32, Math.max(.13, 28 / height)) },
        });
      },
      paint() {
        if (tint.current) paintSpread(tint.current, chart, lines, data, colors);
      },
    };
  }, [colors]);
  const { hostRef, active } = useReplayChart(rows, onSeek, build, playing);
  const days = active.index - rows[0].index;
  const spread = active.pair[0].value - active.pair[1].value;
  const leader = spread < 0 ? 1 : 0;
  return (
    <div className={s.duo}>
      <div className={s.head}>
        <div className={s.lead}>
          {Math.abs(spread) < .005
            ? <strong>{days ? "两股涨跌相当" : "共同起点"}</strong>
            : <><strong style={{ color: colors[leader] }}>{stocks[leader].name}</strong>
              领先 <b>{price(Math.abs(spread))}</b> 个百分点</>}
        </div>
        <time>{shortDate(rows[0].time)} — {shortDate(active.time)} · 收盘</time>
      </div>
      <div className={s.plot}>
        <canvas ref={tint} className={s.tint} aria-hidden />
        <div ref={hostRef} className={s.mount} role="group" tabIndex={0}
          aria-label={stocks[0].name + "与" + stocks[1].name + "区间涨跌。方向键选择日期，回车回到当天。"} />
      </div>
      <div className={s.compare}>
        <span>{days ? days + " 个交易日" : "基准日"}</span>
        <span>区间涨跌</span><span>最大回撤</span><span>收盘价</span>
        {stocks.map(({ symbol, name }, i) => {
          const { value, worst, close } = active.pair[i];
          return (
            <Fragment key={symbol}>
              <strong>
                <i style={{ backgroundColor: colors[i] }} />
                <span>{name}</span>
                <small>{symbol.split(".")[0]}</small>
              </strong>
              <b style={{ color: ink(value) }}>{percent(value)}</b>
              <b>{percent(worst)}</b>
              <b>{price(close)}</b>
            </Fragment>
          );
        })}
      </div>
    </div>
  );
}
