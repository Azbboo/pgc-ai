"use client";

import { hierarchy, treemap } from "d3";
import Link from "next/link";
import { ArrowUpRight, ChevronRight } from "lucide-react";
import { TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { ThemeTacticalLaunch } from "@/components/workstation/TacticalLaunch";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { option, setFilters } from "./discoveryRoute";
import { replayHref } from "@/components/replay/model";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type {
  SectorConstituentItem,
  SectorHistoryPayload,
  SectorResonanceItem as Sector,
} from "@/lib/sectorResonanceApi";
import { signedFlow, sortStocks, stockMeasure, tone } from "./themeDiscovery";
import css from "./SectorMap.module.css";

type Metric = "avg_pct" | "mf_net_yi" | "amount_yi";
type SizeMetric = "amount_yi" | "member_count";
type Props = {
  historical: boolean;
  rows: Sector[];
  selected: Sector;
  stocks: SectorConstituentItem[];
  loading: boolean;
  failed: boolean;
  history?: SectorHistoryPayload;
  onSelect: (code: string) => void;
  inspect: () => void;
  openStock: (code: string) => void;
};

export function valueOfSector(row: Sector, metric: Metric) {
  if (metric === "mf_net_yi" && (row.has_mf === false || (row.has_mf == null && !row.mf_net_yi))) return null;
  const value = row[metric];
  return Number.isFinite(value) ? value : null;
}

function label(row: Sector, metric: Metric) {
  const v = valueOfSector(row, metric);
  return v === null
    ? "待补充"
    : metric === "avg_pct"
      ? fmtPct(v)
      : metric === "amount_yi"
        ? fmtPrice(v, 1) + "亿"
        : signedFlow(v);
}

export function mapLayout(rows: Sector[], metric: SizeMetric, width: number, height: number) {
  if (width < 1 || height < 1) return [];
  const count = width < 480 ? 14 : width < 700 ? 22 : 32;
  const top = rows
    .filter((s) => Number.isFinite(s[metric]) && s[metric] > 0)
    .sort((a, b) => b[metric] - a[metric] || a.sector_code.localeCompare(b.sector_code))
    .slice(0, count);
  if (!top.length) return [];
  type Node = { item?: Sector; children?: Node[] };
  const root = hierarchy<Node>({ children: top.map((item) => ({ item })) }).sum((d) => d.item?.[metric] ?? 0);
  return treemap<Node>()
    .size([width, height])
    .paddingInner(4)
    .round(true)(root)
    .leaves()
    .filter((node) => node.x1 > node.x0 && node.y1 > node.y0)
    .map((n) => ({ row: n.data.item!, left: n.x0, top: n.y0, width: n.x1 - n.x0, height: n.y1 - n.y0 }));
}

function Curve({ values, area = false }: { values?: number[]; area?: boolean }) {
  const id = useId();
  if (!values || values.length < 2 || !values.every(Number.isFinite)) return null;
  const lo = Math.min(...values),
    range = Math.max(...values) - lo;
  const line = values
    .map((v, i) => (i * 200) / (values.length - 1) + "," + (range ? 54 - 48 * ((v - lo) / range) : 30))
    .join(" ");
  return (
    <svg className={area ? css.curve : css.spark} viewBox="0 0 200 60" preserveAspectRatio="none" aria-hidden>
      {area && (
        <>
          <defs>
            <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
              <stop stopColor="currentColor" stopOpacity=".32" />
              <stop offset="1" stopColor="currentColor" stopOpacity=".01" />
            </linearGradient>
          </defs>
          <polygon points={"0,60 " + line + " 200,60"} fill={"url(#" + id + ")"} />
        </>
      )}
      <polyline
        points={line}
        fill="none"
        stroke="currentColor"
        strokeWidth={area ? 2 : 1.25}
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

function Heat({ rows, selected, onSelect }: Props) {
  const params = useSearchParams();
  const scale = option<SizeMetric>(params.get("area"), ["member_count"], "amount_yi");
  const metric = option<Metric>(params.get("color"), ["mf_net_yi"], "avg_pct");
  const setScale = (area: SizeMetric) => setFilters({ area });
  const setMetric = (color: Metric) => setFilters({ color });
  const host = useRef<HTMLDivElement>(null);
  const [[width, height], resize] = useState([0, 0]);
  useEffect(() => {
    if (!host.current) return;
    const observer = new ResizeObserver(([entry]) =>
      resize([entry.contentRect.width, entry.contentRect.height])
    );
    observer.observe(host.current);
    return () => observer.disconnect();
  }, []);
  const tiles = useMemo(() => mapLayout(rows, scale, width, height), [rows, scale, width, height]);
  const ceiling = Math.max(0.01, ...tiles.map((t) => Math.abs(valueOfSector(t.row, metric) ?? 0)));
  const missing = tiles.filter((t) => valueOfSector(t.row, metric) == null).length;
  return (
    <section className={css.heat}>
      <header>
        <h2>{selected.level === "INDUSTRY" ? "行业" : selected.level === "SUPER" ? "大类" : "题材"}热力图</h2>
        <label>
          <span>面积按</span>
          <select
            aria-label="热力图面积"
            value={scale}
            onChange={(e) => setScale(e.target.value === "amount_yi" ? "amount_yi" : "member_count")}
          >
            <option value="amount_yi">成交额</option>
            <option value="member_count">成分数</option>
          </select>
        </label>
        <div className={css.group}>
          <button aria-pressed={metric === "avg_pct"} onClick={() => setMetric("avg_pct")}>
            涨跌幅
          </button>
          <button aria-pressed={metric === "mf_net_yi"} onClick={() => setMetric("mf_net_yi")}>
            主力净额
          </button>
        </div>
      </header>
      <div ref={host} className={css.box}>
        {width > 0 && !tiles.length && <p className={css.info}>暂无可用数据，请切换面积指标</p>}
        {tiles.map(({ row, left, top, width: w, height: h }) => {
          const n = valueOfSector(row, metric);
          const fill = !n
            ? "#334054"
            : "color-mix(in srgb,var(--" +
              (n > 0 ? "up" : "down") +
              ") " +
              (30 + 47 * Math.sqrt(Math.abs(n) / ceiling)) +
              "%,#131b29)";
          const title = row.sector_name + "　" + label(row, metric) + "　成交额 " + label(row, "amount_yi");
          return (
            <button
              key={row.sector_code}
              title={title}
              aria-label={title}
              aria-pressed={row.sector_code === selected.sector_code}
              className={css.tile}
              onClick={() => onSelect(row.sector_code)}
              style={{
                left,
                top,
                width: w,
                height: h,
                background: fill,
                fontSize: w > 145 && h > 85 ? 17 : w > 84 && h > 55 ? 14 : 11,
              }}
            >
              {h > 15 && <strong>{row.sector_name}</strong>}
              {h > 42 && w > 52 && <span>{label(row, metric)}</span>}
              {h > 98 && w > 116 && <Curve values={row.sparkline} />}
            </button>
          );
        })}
      </div>
      <footer>
        已载入 {rows.length} 个 · 显示前 {tiles.length} 个
        {missing > 0 && <span>灰色 {missing} 个待补充</span>}
        <span className={css.legend}>
          {metric === "avg_pct" ? "下跌" : "流出"}
          <i />
          {metric === "avg_pct" ? "上涨" : "流入"}
        </span>
      </footer>
    </section>
  );
}

function Board({ rows, selected, onSelect }: Props) {
  const metric = option<Metric>(useSearchParams().get("board"), ["avg_pct", "mf_net_yi"], "amount_yi");
  const change = (board: Metric) => setFilters({ board });
  const board = rows.filter((s) => valueOfSector(s, metric) != null).sort((a, b) => b[metric] - a[metric]);
  const max = Math.max(0.01, ...board.map((b) => Math.abs(b[metric])));
  return (
    <section className={css.board}>
      <header>
        <h2>板块排行</h2>
        <div className={css.group}>
          {(
            [
              ["amount_yi", "成交额"],
              ["mf_net_yi", "主力净额"],
              ["avg_pct", "涨幅"],
            ] as const
          ).map(([key, name]) => (
            <button key={key} aria-pressed={metric === key} onClick={() => change(key)}>
              {name}
            </button>
          ))}
        </div>
      </header>
      {!board.length && <p className={css.info}>暂无可核验的主力净额</p>}
      <div className={css.rows}>
        {board.map((s, i) => (
          <button
            key={s.sector_code}
            className={css.row}
            aria-pressed={s.sector_code === selected.sector_code}
            onClick={() => onSelect(s.sector_code)}
          >
            <small>{String(i + 1).padStart(2, "0")}</small>
            <b>{s.sector_name}</b>
            <i
              style={{
                width: (100 * Math.abs(s[metric])) / max + "%",
                background:
                  metric === "amount_yi"
                    ? "rgb(var(--control-rgb))"
                    : s[metric] > 0
                      ? "var(--up)"
                      : "var(--down)",
              }}
            />
            <span>{label(s, metric === "avg_pct" ? "amount_yi" : metric)}</span>
            <span className={tone(s.avg_pct)}>{fmtPct(s.avg_pct)}</span>
          </button>
        ))}
      </div>
    </section>
  );
}

function Leaders({ stocks, historical, selected, loading, failed, inspect, openStock }: Props) {
  const rows = sortStocks(stocks, "amount_yi", false)
    .filter((s) => s.amount_yi > 0)
    .slice(0, 10);
  const pool = rows.slice(0, 9).map((s) => s.symbol);
  return (
    <section className={css.members}>
      <header>
        <h2>活跃成分股</h2>
        <strong>{selected.sector_name}</strong>
        {pool.length > 1 && (
          <Link href={replayHref(pool, selected.trade_date, pool[0], 1) + (historical ? "&cutoff=1" : "")}>
            回放前 {pool.length} 只<ArrowUpRight size={13} />
          </Link>
        )}
        <button onClick={inspect}>
          查看全部
          <ChevronRight size={13} />
        </button>
      </header>
      {!rows.length ? (
        loading ? <TableRowsSkeleton rows={5} cols={5} compact /> : (
          <p className={css.info}>{failed ? "成分暂时无法读取" : "暂无可核对的成交额"}</p>
        )
      ) : (
        <div className={css.rows}>
          <div className={css.memberHead}>
            <div className={css.member}>
              <b>已载入成分</b>
              <span>收盘价</span>
              <span>涨跌幅</span>
              <span>成交额 ↓</span>
              <span>近五日</span>
              <span>量比</span>
            </div>
            {!historical && <span className={css.memberAct}>推演</span>}
          </div>
          {rows.map((s) => (
            <div className={css.memberRow} key={s.symbol}>
              <button
                type="button"
                className={css.member}
                data-preview-symbol={s.symbol}
                data-stock-name={s.name}
                onClick={() => openStock(s.symbol)}
              >
                <b>
                  {s.name}
                  <small>{s.code}</small>
                </b>
                <span>{s.price > 0 ? fmtPrice(s.price) : "—"}</span>
                <span className={tone(s.pct_chg)}>{fmtPct(s.pct_chg)}</span>
                <span>{fmtPrice(s.amount_yi)}亿</span>
                <span className={tone(stockMeasure(s, "ret_5d_pct"))}>
                  {fmtPct(stockMeasure(s, "ret_5d_pct"))}
                </span>
                <span>{fmtPrice(stockMeasure(s, "vol_ratio_5d"))}</span>
              </button>
              {!historical && (
                <div className={css.memberAct}>
                  <ThemeTacticalLaunch symbol={s.symbol} price={s.price} />
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function History({ selected, history, inspect }: Props) {
  const series = history?.series ?? [];
  const end = series.at(-1);
  return (
    <section className={css.history}>
      <header>
        <h2>{selected.sector_name}</h2>
        <span className={tone(selected.avg_pct)}>{fmtPct(selected.avg_pct)}</span>
        <button onClick={inspect}>
          板块研究
          <ChevronRight size={14} />
        </button>
      </header>
      {end && series.length > 1 ? (
        <>
          <div>
            近 {series.length} 日累计涨幅<span className={tone(end.cum_pct)}>{fmtPct(end.cum_pct)}</span>
          </div>
          <Curve area values={series.map((s) => s.cum_pct)} />
          <div>
            <time>{series[0].trade_date}</time>
            <time>{end.trade_date}</time>
          </div>
        </>
      ) : (
        <p className={css.info}>历史走势待补充</p>
      )}
      <footer>
        红盘占比 <b>{fmtPct(selected.red_ratio_pct, 1, false)}</b>
        <span>涨停 {selected.has_limits === false ? "—" : selected.zt_cnt} 家</span>
      </footer>
    </section>
  );
}

export function SectorMap(props: Props) {
  return (
    <div className={css.layout}>
      <Heat {...props} />
      <Board {...props} />
      <Leaders {...props} />
      <History {...props} />
    </div>
  );
}
