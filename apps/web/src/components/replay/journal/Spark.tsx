import { useId } from "react";
import { area, curveMonotoneX, line } from "d3";
import { changeAt, type ReplayStock } from "../model";

export function Spark({
  stock,
  index,
  large = false,
  className,
}: {
  stock: ReplayStock;
  index: number;
  large?: boolean;
  className?: string;
}) {
  const id = "replay-" + useId().replaceAll(":", "");
  const width = large ? 294 : 65;
  const height = large ? 90 : 26;
  const margin = large ? 9 : 3;
  const rate = changeAt(stock, index);
  const ink = large
    ? "var(--replay-accent)"
    : rate == null || !rate
      ? "var(--replay-muted)"
      : rate > 0
        ? "var(--up)"
        : "var(--down)";
  const values = stock.bars
    .slice(Math.max(0, index - (large ? 15 : 9)), index + 1)
    .map((bar) => (bar?.close && Number.isFinite(bar.close) && bar.close > 0 ? bar.close : null));
  const valid = values.filter((v): v is number => v != null);
  const min = Math.min(...valid);
  const max = Math.max(...valid);
  const x = (_v: number | null, i: number) =>
    values.length < 2 ? width / 2 : 3 + ((width - 6) * i) / (values.length - 1);
  const y = (v: number | null) =>
    max > min && v != null ? margin + (height - 2 * margin) * ((max - v) / (max - min)) : height / 2;
  const curve = line<number | null>()
    .defined((v) => v != null)
    .x(x)
    .y(y)
    .curve(curveMonotoneX)(values);
  const fill = area<number | null>()
    .defined((v) => v != null)
    .x(x)
    .y1(y)
    .y0(height)
    .curve(curveMonotoneX)(values);
  const last = values.at(-1);
  return (
    <svg
      aria-hidden
      className={className}
      width={width}
      height={height}
      viewBox={"0 0 " + width + " " + height}
      preserveAspectRatio="none"
    >
      <defs>
        <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
          <stop stopColor={ink} stopOpacity=".32" />
          <stop offset="1" stopColor={ink} stopOpacity="0" />
        </linearGradient>
      </defs>
      {fill && <path d={fill} fill={"url(#" + id + ")"} />}
      {curve && (
        <path
          d={curve}
          fill="none"
          stroke={ink}
          strokeWidth={large ? 2 : 1.5}
          vectorEffect="non-scaling-stroke"
        />
      )}
      {values.map(
        (v, i) =>
          v != null &&
          values[i - 1] == null &&
          values[i + 1] == null && <circle key={i} cx={x(v, i)} cy={y(v)} r={large ? 3 : 1.5} fill={ink} />
      )}
      {large && last != null && (
        <>
          <path d={"M3 " + y(last) + "H291"} stroke={ink} strokeOpacity=".38" strokeDasharray="3 4" />
          <circle
            cx={x(last, values.length - 1)}
            cy={y(last)}
            r={4}
            stroke="var(--replay-panel)"
            strokeWidth={2}
            fill={ink}
          />
        </>
      )}
    </svg>
  );
}
