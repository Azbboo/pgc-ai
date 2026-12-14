"use client";

import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { useSheetField } from "@/hooks/useSheetField";
import { useSearchParams } from "next/navigation";
import dynamic from "next/dynamic";
import { ChartCandlestick, Search, CalendarRange, Globe2, BookMarked } from "lucide-react";
import { zones, stocks, researchLocation } from "@/components/us/research/links";
import css from "@/components/us/research/StockResearch.module.css";
import Link from "next/link";

import { Suspense, useEffect, useMemo, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, ChevronLeft, RefreshCw } from "lucide-react";
import { UsElitePoolPane } from "@/components/us/UsElitePoolPane";
import { UsUnderlyingKlineChart } from "@/components/us/UsUnderlyingKlineChart";
import { useQuoteClock } from "@/components/us/useQuoteClock";
import { marketStatus, latestQuote } from "@/components/us/usMarketState";
import { easternStamp } from "@/components/us/usSession";
import { usApi } from "@/lib/usApi";
import { fmtPct } from "@/lib/formatters";
import { fmtUsd, normalizeUsBarsForChart } from "@/lib/usOptionsHelpers";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";

const DirectoryView = dynamic(() =>
  import("@/components/us/research/DirectoryView").then((m) => m.DirectoryView)
);
const FinancialView = dynamic(() =>
  import("@/components/us/research/FinancialView").then((m) => m.FinancialView)
);
const WorldView = dynamic(() => import("@/components/us/research/WorldView").then((m) => m.WorldView));
const StudiesView = dynamic(() => import("@/components/us/research/StudiesView").then((m) => m.StudiesView));
const ICONS = [ChartCandlestick, Search, CalendarRange, Globe2, BookMarked];

export default function UsStocksPage() {
  return (
    <Suspense fallback={<WorkspaceRouteSkeleton variant="options" label="正在载入美股行情" />}>
      <UsStocksContent />
    </Suspense>
  );
}

function UsStocksContent() {
  const params = useSearchParams();
  const { zone, us, cn, filing } = researchLocation(params);
  const cutoff = params.get("bj");
  const active = useTerminalStore((s) => s.usSelectedSymbol);
  const select = useTerminalStore((s) => s.setUsSelectedSymbol);
  const setUniverse = useTerminalStore((s) => s.setUsUniverse);
  const enabled = zone === "chart" || zone === "financials";
  const universe = useQuery({ queryKey: ["us", "universe"], queryFn: () => usApi.universe(), enabled });
  const pool = useMemo(() => universe.data?.filter((s) => s.enabled !== false) ?? [], [universe.data]);
  const route = zone + "/" + us;
  const consumed = useRef("");
  const requested = us ? pool.find((item) => item.symbol === us) : null;
  const invalid = !!us && !requested;
  const current =
    requested && consumed.current !== route
      ? requested
      : (pool.find((item) => item.symbol === active) ?? pool[0]);
  useEffect(() => {
    if (universe.data) setUniverse(universe.data);
  }, [setUniverse, universe.data]);
  useEffect(() => {
    if (!enabled || !us) consumed.current = "";
    if (!enabled || invalid || !current) return;
    if (us && consumed.current !== route) {
      consumed.current = route;
      if (current.symbol !== active) select(current.symbol);
      return;
    }
    if (current.symbol !== active) select(current.symbol);
    if (us && us !== current.symbol) {
      // A link initializes the chart once. Subsequent local or linked-window changes own it.
      const location = researchLocation(new URLSearchParams(window.location.search));
      if (location.zone === zone && location.us === us && window.location.pathname === "/us/stocks") {
        const historical = zone === "financials" && cutoff !== null;
        window.history.replaceState(
          null,
          "",
          stocks(zone, current.symbol) + (historical ? "&bj=" + encodeURIComponent(cutoff) : "")
        );
      }
    }
  }, [enabled, invalid, current, active, select, us, zone, route, cutoff]);
  const symbol = current?.symbol || active;
  const focus = enabled && !invalid ? symbol : us || active;
  return (
    <div className={`pgc-workspace-frame ${css.desk}`}>
      <nav aria-label="正股工作区" className={css.nav}>
        {zones.map(([z, name], i) => {
          const Icon = ICONS[i];
          return (
            <Link
              key={z}
              aria-current={zone === z ? "page" : undefined}
              scroll={false}
              href={
                z === zone
                  ? "/us/stocks?" + params.toString()
                  : stocks(z, z === "chart" || z === "financials" ? focus : "")
              }
            >
              <Icon size={15} />
              {name}
            </Link>
          );
        })}
      </nav>
      {enabled && invalid ? (
        <div className={css.surface}>
          {universe.isPending ? (
            "正在核对核心池…"
          ) : universe.isError ? (
            <button className={css.tap} onClick={() => void universe.refetch()}>
              重试读取核心池
            </button>
          ) : (
            <p>
              {us} 暂未开放核心池行情。
              <Link href={stocks("directory", us)} className="text-optic">
                查证券目录
              </Link>
            </p>
          )}
        </div>
      ) : zone === "directory" ? (
        <DirectoryView initial={us} key={us} />
      ) : zone === "world" ? (
        <WorldView us={us} cn={cn} />
      ) : zone === "studies" ? (
        <StudiesView key={[us, cn, filing].join("|")} us={us} cn={cn} filing={filing} />
      ) : zone === "financials" ? (
        <FinancialView
          pool={pool}
          symbol={current?.symbol}
          loading={universe.isPending}
          chosen={filing}
          cutoff={cutoff}
          key={JSON.stringify([current?.symbol, cutoff])}
        />
      ) : (
        <ChartView requested={us} selected={current?.symbol} />
      )}
    </div>
  );
}

const PERIODS = [
  { id: "intraday", label: "分时" },
  { id: "day", label: "日线" },
  { id: "week", label: "周线" },
] as const;

function ChartView({ requested, selected }: { requested: string; selected?: string }) {
  const [detail, setDetail] = useSheetField("us/stocks/phone/" + requested, !!requested);
  const select = useTerminalStore((s) => s.setUsSelectedSymbol);
  const period = useTerminalStore((s) => s.usKlinePeriod);
  const setPeriod = useTerminalStore((s) => s.setUsKlinePeriod);
  const open = useTerminalStore((s) => s.setActiveView);

  const universe = useQuery({ queryKey: ["us", "universe"], queryFn: () => usApi.universe() });
  const pool = useMemo(() => universe.data?.filter((s) => s.enabled !== false) ?? [], [universe.data]);
  const current = pool.find((s) => s.symbol === selected);
  const symbol = current?.symbol || "";
  const quote = useQuery({
    queryKey: ["us", "quote", symbol, period],
    queryFn: () => usApi.quote(symbol, period, 120),
    enabled: Boolean(symbol),
    retry: false,
  });
  const source = useRealtimeTickStore((s) => (symbol ? s.usTicks[symbol] : undefined));
  const now = useQuoteClock();
  const bundle = quote.data?.symbol === symbol ? quote.data : undefined;
  const { price, tick } = latestQuote(symbol, bundle, source, now);
  const change = price?.pct_chg;
  const bars = useMemo(() => (bundle?.source_mode === "unavailable" ? [] : (bundle?.bars ?? [])), [bundle]);
  const candles = useMemo(() => normalizeUsBarsForChart(bars, period), [bars, period]);
  const last = candles.at(-1);
  const refreshing = quote.isFetching || universe.isFetching;
  const refresh = () => {
    void universe.refetch();
    if (symbol) void quote.refetch();
  };

  return (
    <div className="flex min-h-0 flex-1 gap-[var(--desk-gap)] bg-app text-xs">
      <div
        className={`${detail ? "hidden" : "block"} min-h-0 w-full shrink-0 md:block md:w-[268px] xl:w-[310px]`}
      >
        <UsElitePoolPane
          universe={pool}
          loading={universe.isPending}
          activeStructure={null}
          activeSpot={price?.price ?? null}
          activePctChg={change ?? null}
          onRetry={refresh}
          onSelected={() => {
            setDetail(true);
          }}
        />
      </div>
      <section
        aria-label="核心正股行情"
        className={`${detail ? "flex" : "hidden"} min-w-0 flex-1 flex-col overflow-y-auto rounded-md border border-hairline bg-panel md:flex`}
      >
        <header className="flex flex-wrap items-center gap-2 border-b border-hairline bg-rail/60 px-3 py-1">
          <button
            type="button"
            onClick={() => setDetail(false)}
            className="inline-flex h-8 items-center text-optic md:hidden"
          >
            <ChevronLeft size={16} />
            标的
          </button>
          <h1 className="text-base font-semibold">{symbol || "核心正股"}</h1>
          <span className="text-ink2">{current?.name_cn}</span>
          {current?.sector && <span className="pl-1 text-ink2">{current.sector}</span>}
          <button
            type="button"
            onClick={refresh}
            disabled={refreshing}
            aria-label="刷新正股行情"
            className="ml-auto grid size-8 place-items-center rounded-md text-ink2 hover:bg-subtle"
          >
            <RefreshCw size={15} className={refreshing ? "animate-spin" : ""} />
          </button>
          {symbol && (
            <Link
              href={"/us/review?account=actual&symbol=" + encodeURIComponent(symbol)}
              className="inline-flex h-8 items-center rounded-md px-2 text-xs text-optic hover:bg-optic/10"
            >
              个人成交
            </Link>
          )}
          <button
            type="button"
            disabled={!symbol}
            onClick={() => {
              if (symbol) select(symbol);
              open("us_options");
            }}
            className="inline-flex h-8 items-center gap-1 rounded-md bg-optic/10 px-3 text-optic hover:bg-optic/20 disabled:opacity-50"
          >
            查看期权链 <ArrowRight size={14} />
          </button>
        </header>
        {!current ? (
          <div className="grid flex-1 place-items-center text-ink2">
            {universe.isPending ? "正在读取核心标的…" : "暂无可用标的，可重新加载核心池。"}
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 border-b border-hairline px-3 py-2">
              <strong className="font-mono-num text-2xl">{fmtUsd(price?.price)}</strong>
              {change != null && (
                <b
                  className={`font-mono-num text-sm ${change > 0 ? "text-up" : change < 0 ? "text-down" : "text-ink2"}`}
                >
                  {fmtPct(change)}
                </b>
              )}
              <span
                className={`font-mono-num ${price && price.is_delayed !== false ? "text-gold" : "text-ink2"}`}
              >
                {quote.isPending && !price ? "读取行情…" : marketStatus(price)} {price?.trade_date}
              </span>
              {price && (
                <span className="font-mono-num text-ink2">
                  {easternStamp(price.timestamp_et) ? `美东 ${easternStamp(price.timestamp_et)}` : "时间待核"}
                </span>
              )}
              <div className="ml-auto flex gap-1" role="group" aria-label="行情周期">
                {PERIODS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    aria-pressed={period === p.id}
                    onClick={() => setPeriod(p.id)}
                    className="h-8 rounded-md px-3 text-ink2 hover:bg-subtle aria-pressed:bg-optic/15 aria-pressed:text-optic"
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>
            {quote.isError && (
              <p className="bg-gold/10 px-4 py-2 text-gold">本次行情更新失败，请稍后刷新。</p>
            )}
            <div className="min-h-[235px] flex-1 ">
              <UsUnderlyingKlineChart
                area="stocks"
                symbol={symbol}
                period={period}
                bars={bars}
                structure={null}
                showGexOverlay={false}
                liveTick={tick}
                loading={quote.isPending}
                unavailableReason={bundle?.unavailable_reason}
              />
            </div>
            {last && (
              <dl className="font-mono-num grid grid-cols-2 gap-2 border-y border-hairline bg-rail/60 p-3 text-ink2 sm:grid-cols-4">
                <div>
                  最近开盘<dd className="mt-1 text-sm text-ink1">{fmtUsd(last.open)}</dd>
                </div>
                <div>
                  最近最高<dd className="mt-1 text-sm text-ink1">{fmtUsd(last.high)}</dd>
                </div>
                <div>
                  最近最低<dd className="mt-1 text-sm text-ink1">{fmtUsd(last.low)}</dd>
                </div>
                <div>
                  最近收盘<dd className="mt-1 text-sm text-ink1">{fmtUsd(last.close)}</dd>
                </div>
              </dl>
            )}
            <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-ink2">
              <div className="flex flex-wrap gap-2">
                <Link className={css.tap} href={stocks("financials", symbol)}>
                  查看财报窗口
                </Link>
                <Link className={css.tap} href={stocks("world", symbol)}>
                  查产业关联
                </Link>
              </div>
              <button
                type="button"
                onClick={() => open("us_lab")}
                className="h-8 rounded-md bg-subtle px-3 text-ink1 hover:text-optic"
              >
                进入策略沙盘
              </button>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
