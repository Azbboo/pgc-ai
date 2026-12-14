import { curveBumpX, line } from "d3";
import { useId, useLayoutEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { ranked, type ReplaySurfaceProps } from "../model";
import { ink, percent, shortDate } from "./series";
import s from "./graphics.module.css";

const darkColors = ["#b99fff", "#f6b76d", "#57c7c1", "#f395aa", "#88acf9", "#91d49a", "#9d96d9", "#7bdcf7", "#c59b87"];
const lightColors = ["#7453d3", "#b75d18", "#138989", "#c74876", "#3659b4", "#408053", "#6863a2", "#197bb5", "#a56355"];
const point = line<{ x: number; y: number; rank: number | null }>()
  .defined(p => p.rank != null)
  .x(p => p.x).y(p => p.y).curve(curveBumpX);

type Hover = { symbol: string; day: number; x: number; y: number };
type View = { width: number; height: number; step: number; index: number; period: number; pool: string; selected: string };

function useSlide(view: View) {
  const svg = useRef<SVGSVGElement>(null);
  const prev = useRef<View>(null);
  useLayoutEffect(() => {
    const frame = svg.current;
    const last = prev.current;
    prev.current = view;
    if (!frame || !frame.animate || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const moving: Animation[] = [];
    const timing = { duration: 300, easing: "cubic-bezier(.18,.72,.34,1)" };
    if (last?.step === view.step && last.period === view.period && last.height === view.height &&
        last.width === view.width && last.pool === view.pool && view.index === last.index + 1) {
      for (const node of frame.querySelectorAll("[data-strand]")) {
        moving.push(node.animate([{ transform: `translateX(${view.step}px)` }, { transform: "translateX(0)" }], timing));
      }
      for (const node of frame.querySelectorAll("[data-prior]")) {
        moving.push(node.animate([{ opacity: 1 }, { opacity: 1 }, { opacity: 0 }], timing));
      }
      for (const node of frame.querySelectorAll("[data-y]")) {
        const offset = Number(node.getAttribute("data-y"));
        if (offset) moving.push(node.animate([
          { transform: `translateY(${offset}px)`, opacity: .12 },
          { transform: "translateY(0)", opacity: 1 },
        ], timing));
      }
    } else if (last?.selected !== view.selected || !last.width) {
      const lead = frame.querySelector("[data-selected-path]");
      if (lead) moving.push(lead.animate([
        { strokeDasharray: "1", strokeDashoffset: "1" },
        { strokeDasharray: "1", strokeDashoffset: "0" },
      ], { duration: 460, easing: "cubic-bezier(.42,0,.16,1)" }));
    }
    return () => moving.forEach(a => a.cancel());
  }, [view]);
  return svg;
}

export function RankTracks({
  dates, stocks, selected, period, index, onSeek, onSelect, onCompare, onOpenStock, playing, light,
}: ReplaySurfaceProps & { light: boolean }) {
  const id = useId().replace(/[^a-z0-9_-]/gi, "");
  const container = useRef<HTMLDivElement>(null);
  const [{ width, height }, setSize] = useState({ width: 0, height: 0 });
  const [hover, setHover] = useState<Hover | null>(null);
  const [focused, setFocused] = useState("");
  useLayoutEffect(() => {
    const host = container.current;
    if (!host) return;
    const resize = () => setSize({ width: host.clientWidth, height: host.clientHeight });
    const observer = new ResizeObserver(resize);
    observer.observe(host);
    resize();
    return () => observer.disconnect();
  }, []);

  const small = width < 440;
  const dense = height < 285;
  const left = small ? 32 : 42;
  const right = Math.max(left, width - (small ? 93 : width < 560 ? 110 : 146));
  const top = dense ? 22 : small ? 32 : 44;
  const gap = Math.max(1, (height - top - 6) / Math.max(1, stocks.length));
  const weight = Math.max(3, Math.min(10, gap * .145));
  const x0 = Math.max(period, index - (small ? 4 : 6));
  const count = Math.max(0, index - x0 + 1);
  const step = (right - left) / Math.max(1, count - 1);
  const x = (day: number) => right - (index - day) * step;
  const y = (lane: number) => top + (lane + .5) * gap;
  const pool = stocks.map(stock => stock.symbol).join(",");
  const view = useMemo(() => ({ width, height, step, index, period, pool, selected }),
    [width, height, step, index, period, pool, selected]);
  const svg = useSlide(view);
  useLayoutEffect(() => { setHover(null); }, [view, playing]);

  // Ties get neighbouring lanes, but both dots display the actual shared rank.
  const columns = useMemo(() => Array.from({ length: count + 1 }, (_, i) => {
    const day = x0 + i - 1;
    const rows = ranked(stocks, day, period);
    return { day, rows, lanes: new Map(rows.map((r, lane) => [r.stock.symbol, { ...r, lane }])) };
  }), [count, x0, period, stocks]);
  const current = columns[count];
  const midpoint = (left + right) / 2;
  const maxChange = Math.max(.01, ...current.rows.map(r => Math.abs(r.change ?? 0)));
  const target = playing ? selected : hover?.symbol || focused || selected;
  const order = [...current.rows].sort((a, b) =>
    Number(a.stock.symbol === target) - Number(b.stock.symbol === target));
  const tipRow = hover && columns[hover.day - x0 + 1]?.lanes.get(hover.symbol);
  const hit = (event: MouseEvent) => {
    const box = svg.current!.getBoundingClientRect();
    const px = event.clientX - box.left, py = event.clientY - box.top;
    const day = Math.max(x0, Math.min(index, index - Math.round((right - px) / Math.max(1, step))));
    return { x: px, y: py, day };
  };
  const pick = (symbol: string, day: number, compare: boolean) => {
    if (compare) return onCompare(symbol);
    if (day === index && symbol === selected && onOpenStock) return onOpenStock();
    onSelect(symbol);
    if (day !== index) onSeek(day);
  };

  if (!count || !columns.slice(1).some(c => c.rows.some(r => r.rank != null))) {
    return <div className={s.empty} ref={container}>缺少可比收盘价，试试缩短周期或向后播放。</div>;
  }

  return (
    <div ref={container} className={s.tracks}>
      {width > 0 && height > 0 && (
        <svg ref={svg} width={width} height={height} viewBox={`0 0 ${width} ${height}`}
          aria-label={`按${period}日涨跌幅排名，第 1 名在上方。按住 Shift 键选择对照股票。`}
          role="group" onPointerLeave={() => setHover(null)}>
          <defs>
            <linearGradient id={id + "hot"} gradientUnits="userSpaceOnUse" x1={left} x2={right}>
              <stop stopColor={light ? "#286ab5" : "#5cd5fc"} />
              <stop offset="1" stopColor={light ? "#8334c7" : "#dd9bff"} />
            </linearGradient>
            <clipPath id={id + "film"}>
              <rect x={left - 15} width={right - left + 30} height={height} />
            </clipPath>
          </defs>
          {columns.slice(1).map(({ day }) => (
            <g key={day} className={s.day} transform={`translate(${x(day)},0)`}
              onClick={() => onSeek(day)} onPointerEnter={() => setHover(null)}>
              <rect x={-step / 2} width={step} height={height} fill="transparent" />
              <line y1={top - 3} y2={height - 6} stroke="var(--replay-line)" strokeDasharray="3 5" />
              <text textAnchor="middle" y={dense ? 14 : small ? 18 : 22}
                className={day === index ? s.today : undefined}>{shortDate(dates[day])}</text>
            </g>
          ))}
          {count === 1 && (
            <g className={s.place} textAnchor="middle">
              <text x={midpoint} y={dense ? 14 : small ? 18 : 22}>0%</text>
              <line x1={midpoint} x2={midpoint} y1={top - 3} y2={height - 6} stroke="var(--replay-line)" />
            </g>
          )}
          {columns[1].rows.map(({ rank }, i) => (
            <text key={i} x={small ? 6 : 5} y={y(i) + 4} className={s.place}>{rank ?? "—"}</text>
          ))}
          {order.map(({ stock, change }) => {
            const k = stock.symbol;
            const hot = k === target;
            const chosen = selected === k;
            const tint = (light ? lightColors : darkColors)[stocks.indexOf(stock)];
            const pts = columns.map(c => {
              const row = c.lanes.get(k)!;
              return { x: x(c.day), y: y(row.lane), rank: row.rank, day: c.day };
            });
            const group = (points: typeof pts, prior: boolean) => {
              const d = point(points) ?? "";
              const gradient = `url(#${id}hot)`;
              return (
                <g data-prior={prior || undefined} opacity={prior ? 0 : 1} pointerEvents={prior ? "none" : undefined}>
                  <g fill="none" strokeLinecap="round">
                    <path d={d} stroke="var(--replay-bg)" strokeWidth={weight + 3} />
                    {hot && <path d={d} className={s.halo} stroke={gradient} strokeWidth={weight * 2.5} />}
                    <path d={d} stroke={hot ? gradient : tint} strokeWidth={hot ? weight * 1.34 : weight}
                      pathLength={1} data-selected-path={chosen && !prior || undefined} className={s.river} />
                    {!prior && <path d={d} stroke="transparent" strokeWidth={Math.max(17, weight * 1.6)} />}
                  </g>
                  {(prior ? points.slice(0, 1) : points).map(p => p.rank != null && (
                    <g key={p.day} transform={`translate(${p.x},${p.y})`}>
                      <circle className={s.dot} r={hot ? Math.min(12, gap * .36) : Math.min(3, weight * .34)} />
                      {!prior && <circle r={Math.min(13, gap * .48)} fill="transparent" />}
                      {hot && <text textAnchor="middle" dy=".36em" className={s.dotRank}>{p.rank}</text>}
                    </g>
                  ))}
                </g>
              );
            };
            return (
              <g key={k} className={s.trace} data-hot={hot} aria-hidden
                onPointerMove={e => {
                  if (e.pointerType === "mouse" && !playing) setHover({ ...hit(e), symbol: k });
                }}
                onClick={e => pick(k, hit(e).day, e.shiftKey)}>
                {count === 1 && change != null && <line
                  x1={midpoint} x2={midpoint + (midpoint - left - 15) * change / maxChange}
                  y1={pts[count].y} y2={pts[count].y} stroke={ink(change)} strokeLinecap="round"
                  strokeWidth={hot ? weight * 1.5 : weight} strokeOpacity={hot ? 1 : .52} />}
                <g clipPath={`url(#${id}film)`}>
                  <g data-strand="">
                    {x0 > period && group(pts.slice(0, 2), true)}
                    {group(pts.slice(1), false)}
                  </g>
                </g>
              </g>
            );
          })}
          {/* Keep labels in rank order for keyboard navigation even as a ribbon moves to the foreground. */}
          {current.rows.map(({ stock, rank, change }, lane) => {
            const k = stock.symbol;
            const hot = k === target;
            const chosen = k === selected;
            const prev = columns[count - 1].lanes.get(k)!;
            const lift = rank == null || prev.rank == null ? null : prev.rank - rank;
            const tied = rank != null && order.some(r => r.stock.symbol !== k && r.rank === rank);
            const value = tied ? `并${rank} ${percent(change, 1)}` : percent(change);
            return (
              <g key={k} role="button" tabIndex={0} className={s.trace}
                aria-pressed={chosen} data-hot={hot} aria-label={`${stock.name}，${rank ? "第 " + rank + " 名，" + value : "缺少收盘价"}`}
                onFocus={event => { if (event.currentTarget.matches(":focus-visible")) setFocused(k); }} onBlur={() => setFocused("")}
                onKeyDown={e => {
                  if (e.key !== "Enter" && e.key !== " ") return;
                  e.stopPropagation();
                  e.preventDefault();
                  pick(k, index, e.shiftKey);
                }}
                onPointerEnter={() => { if (!playing) setHover({ day: index, symbol: k, x: width, y: y(lane) }); }}
                onPointerLeave={() => setHover(null)}
                onClick={e => pick(k, index, e.shiftKey)}>
                <g transform={`translate(${right + (small ? 19 : 23)},${y(lane)})`}>
                  <g data-y={Math.sign(prev.lane - lane) * Math.min(6, gap * .08)}>
                    <rect x="-6" y={-gap * .47} width={width - right - 12} height={gap * .94} fill="transparent" />
                    <text y={gap < 27 ? 4 : -2} className={s.name}>
                      {stock.name.length > 6 ? stock.name.slice(0, 5) + "…" : stock.name}
                    </text>
                    {gap >= 27 && <text y={small || gap < 34 ? 11 : 16} className={s.value} fill={ink(change)}>{value}</text>}
                    {width >= 560 && <text x={width - right - 31} textAnchor="end" y="4" className={s.lift}>
                      {lift ? (lift > 0 ? "↑ " : "↓ ") + Math.abs(lift) : "—"}
                    </text>}
                  </g>
                </g>
              </g>
            );
          })}
        </svg>
      )}
      {hover && !playing && tipRow && hover.x < right + 16 && (
        <div className={s.tip} style={{
          left: Math.max(0, Math.min(width - 176, hover.x - 84)),
          top: Math.max(0, Math.min(height - 80, hover.y < 94 ? hover.y + 22 : hover.y - 87)),
        }}>
          <div>{tipRow.stock.name}<time>{shortDate(dates[hover.day])}</time></div>
          <div><b>{tipRow.rank == null ? "未排名" : `第 ${tipRow.rank} 名`}</b>
            <span style={{ color: ink(tipRow.change) }}>{percent(tipRow.change)}</span></div>
        </div>
      )}
    </div>
  );
}
