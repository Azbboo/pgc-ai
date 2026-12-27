"use client";

import { useQuery } from "@tanstack/react-query";
import {
  createContext,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import styles from "./QuoteList.module.css";

interface ReplaySparkWindow {
  dates: string[];
  stocks: Array<{ symbol: string; bars: Array<{ close?: number | null } | null> }>;
}

const Groups = createContext<Map<string, string> | null>(null);

// A single market request serves up to nine neighbours. Scrolling never fans out
// to one daily-chart request per symbol, and hidden panes have no active observers.
export function TrendRows({ symbols, children }: { symbols?: string[]; children: ReactNode }) {
  const key = symbols?.join(",");
  const groups = useMemo(() => {
    if (!key) return null;
    const codes = Array.from(new Set(key.toUpperCase().split(","))).filter((s) =>
      /^\d{6}\.(SH|SZ|BJ)$/.test(s)
    );
    const map = new Map<string, string>();
    for (let i = 0; i < codes.length; i += 9) {
      const group = codes.slice(i, i + 9);
      const batch = group.slice().sort().join(",");
      for (const code of group) map.set(code, batch);
    }
    return map;
  }, [key]);
  return <Groups.Provider value={groups}>{children}</Groups.Provider>;
}

export function QuoteTrend({ symbol }: { symbol: string }) {
  const group = useContext(Groups);
  if (!group) return null;
  const code = symbol.toUpperCase();
  const batch = group.get(code);
  return batch ? (
    <PriceCurve symbol={code} batch={batch} />
  ) : (
    <span className={styles.spark} aria-hidden>
      —
    </span>
  );
}

function PriceCurve({ symbol, batch }: { symbol: string; batch: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const id = useId();
  const [visible, setVisible] = useState(false);
  const asOf = useTerminalStore((s) => s.rollingDays.at(-1)?.iso);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  useEffect(() => {
    const cell = ref.current;
    if (!cell) return;
    const observer = new IntersectionObserver(([entry]) =>
      setVisible(entry.isIntersecting && entry.boundingClientRect.width > 0)
    );
    observer.observe(cell);
    return () => observer.disconnect();
  }, []);
  const query = useQuery({
    queryKey: ["market", "close-history", owner ?? null, batch, asOf],
    queryFn: ({ signal }) => {
      const q = new URLSearchParams({ symbols: batch, days: "20" });
      if (asOf) q.set("as_of", asOf);
      return request<ReplaySparkWindow>("/market/replay?" + q, { signal });
    },
    enabled: visible && Boolean(asOf),
    staleTime: 300000,
    gcTime: 60000,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const stock = query.data?.stocks.find((item) => item.symbol === symbol);
  const series = stock?.bars.map((bar) => bar?.close) ?? [];
  const data = series.filter((n): n is number => n != null && n > 0 && Number.isFinite(n));
  const first = data[0],
    last = data.at(-1);
  if (!last || data.length < 2)
    return (
      <span ref={ref} className={styles.spark} aria-hidden>
        —
      </span>
    );
  const floor = Math.min(...data),
    span = Math.max(...data) - floor;
  const color = last === first ? "var(--ink-2)" : last > first ? "var(--up)" : "var(--down)";
  const segments: string[][] = [];
  series.forEach((price, i) => {
    if (!price || !Number.isFinite(price)) return;
    if (!series[i - 1]) segments.push([]);
    const x = (i / (series.length - 1)) * 60;
    const y = span ? 23 - ((price - floor) / span) * 20 : 13;
    segments[segments.length - 1].push(x.toFixed(1) + "," + y.toFixed(1));
  });
  const title =
    "截至 " +
    query.data?.dates.at(-1) +
    " · 近 " +
    series.length +
    " 日收盘走势，" +
    data.length +
    " 日有报价";
  return (
    <span ref={ref} className={styles.spark} title={title}>
      <svg aria-hidden viewBox="0 0 60 26" preserveAspectRatio="none" width="100%" height="26">
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
            <stop stopColor={color} stopOpacity=".25" />
            <stop offset="1" stopColor={color} stopOpacity="0" />
          </linearGradient>
        </defs>
        {segments.map((points) => {
          const start = points[0].split(",")[0];
          const end = points[points.length - 1].split(",")[0];
          return (
            <g key={start}>
              <polygon fill={"url(#" + id + ")"} points={[start + ",26", ...points, end + ",26"].join(" ")} />
              <polyline
                points={points.join(" ")}
                fill="none"
                stroke={color}
                strokeWidth="1.5"
                vectorEffect="non-scaling-stroke"
                strokeLinejoin="round"
              />
            </g>
          );
        })}
      </svg>
    </span>
  );
}
