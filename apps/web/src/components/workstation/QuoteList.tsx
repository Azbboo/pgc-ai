"use client";

import { ArrowDown, ArrowUp, ChevronsUpDown, RefreshCw } from "lucide-react";
import { useLayoutEffect, useRef, type ReactNode } from "react";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { currentQuoteFields } from "@/stores/layoutPreferences";
import { useTerminalStore, type TickFlashInfo } from "@/stores/useTerminalStore";
import { nextQuoteOrder, type QuoteOrder, type QuoteMetric } from "./watchlistOrder";
import { QuoteTrend, TrendRows } from "./QuoteTrend";
import styles from "./QuoteList.module.css";

interface QuoteActions {
  onSelect: (symbol: string) => void;
}

export interface QuoteListProps extends QuoteActions {
  order: QuoteOrder;
  onOrder: (order: QuoteOrder) => void;
}

export function QuoteHeader({
  order,
  onOrder,
  leading,
  trends = false,
  auction = false,
  sealOnly = false,
}: Pick<QuoteListProps, "order" | "onOrder"> & {
  leading: [QuoteMetric, string][];
  trends?: boolean;
  auction?: boolean;
  sealOnly?: boolean;
}) {
  const { trends: showTrends, changeFirst } = useTerminalStore(currentQuoteFields);
  function sortButton(metric: QuoteMetric, label: string) {
    const active = order?.metric === metric;
    const Icon = active ? (order.ascending ? ArrowUp : ArrowDown) : ChevronsUpDown;
    const next = nextQuoteOrder(order, metric);
    const action = next ? `按${label}${next.ascending ? "升" : "降"}序排列` : "恢复默认顺序";
    return (
      <button
        type="button"
        key={metric}
        title={action}
        aria-label={active ? `${label}已按${order.ascending ? "升" : "降"}序排列，点击${action}` : action}
        aria-pressed={active}
        onClick={() => onOrder(next)}
        className={`inline-flex h-7 items-center justify-end gap-px whitespace-nowrap text-[11px] transition-colors ${active ? "font-semibold text-optic" : "hover:text-ink1"}`}
      >
        {label}
        <Icon aria-hidden size={11} className={active ? "" : "opacity-70"} />
      </button>
    );
  }

  const price = sealOnly ? sortButton("seal", "封单额") : sortButton("price", auction ? "撮合价" : "现价");
  const change = sortButton("change", auction ? "竞价涨幅" : "涨跌幅");
  return (
    <div
      role="group"
      aria-label="行情排序"
      data-change-first={changeFirst}
      className={`${styles.columns} ${styles.heading} shrink-0 border-b border-hairline bg-rail/60 text-ink2`}
    >
      <div className="flex items-center gap-2">
        {leading.map(([metric, label]) => sortButton(metric, label))}
      </div>
      {trends && showTrends !== false && <span className={styles.spark}>近20日</span>}
      {changeFirst ? [change, price] : [price, change]}
    </div>
  );
}

interface QuoteRowProps extends QuoteActions {
  symbol: string;
  name: string;
  price?: number | null;
  amountLabel?: string;
  change?: number | null;
  flash?: TickFlashInfo;
  prefix?: ReactNode;
  badge?: ReactNode;
  action?: ReactNode;
  children?: ReactNode;
  title?: string;
}

export function QuoteRow({
  symbol,
  name,
  price,
  amountLabel,
  change,
  flash,
  prefix,
  badge,
  action,
  children,
  title,
  onSelect,
}: QuoteRowProps) {
  const active = useTerminalStore((s) => s.activeSymbol.toUpperCase() === symbol.toUpperCase());
  const { details, changeFirst } = useTerminalStore(currentQuoteFields);
  const tone = (change ?? 0) > 0 ? "text-up" : (change ?? 0) < 0 ? "text-down" : "text-ink2";
  const priceCell = (
    <span
      key={flash?.seq ?? "price"}
      className={`font-mono-num tabular-nums text-right font-medium text-ink1 ${flash ? (flash.dir === "up" ? "tick-flash-up" : "tick-flash-down") : ""}`}
    >
      {amountLabel ?? (price != null && price > 0 ? fmtPrice(price) : "—")}
    </span>
  );
  const changeCell = (
    <span key="change" className={`font-mono-num tabular-nums text-right font-semibold ${tone}`}>
      {fmtPct(change)}
    </span>
  );
  const main = (
    <button
      type="button"
      title={title || `${name} ${symbol.split(".")[0]}`}
      data-stock-symbol={action ? undefined : symbol}
      data-stock-name={name}
      aria-keyshortcuts="Space Shift+F10"
      aria-current={active}
      onClick={() => onSelect(symbol)}
      className={styles.row}
    >
      <span className={styles.columns} data-change-first={changeFirst}>
        <span className="flex min-w-0 items-center gap-1.5">
          {prefix}
          <span className={`truncate font-semibold ${active ? "text-optic" : "text-ink1"}`}>{name}</span>
          {badge}
        </span>
        <QuoteTrend symbol={symbol} />
        {changeFirst ? [changeCell, priceCell] : [priceCell, changeCell]}
      </span>
      {details !== false && children && (
        <span className={styles.detail} data-visible={details}>
          {children}
        </span>
      )}
    </button>
  );
  if (!action) return main;
  return (
    <div className={styles.rowWrap} data-stock-symbol={symbol} data-stock-name={name} aria-current={active}>
      {main}
      <span className={styles.rowAction}>{action}</span>
    </div>
  );
}

export function BoardLabel({ boards }: { boards: number }) {
  if (!Number.isFinite(boards) || boards < 1) return null;
  return (
    <span
      className={`font-mono-num shrink-0 rounded px-1 text-[10px] font-semibold leading-4 ${boards >= 3 ? "bg-gold/15 text-gold" : "bg-subtle text-ink2"}`}
    >
      {boards === 1 ? "首板" : `${boards}板`}
    </span>
  );
}

export function quoteScrollDelta(
  view: Pick<DOMRect, "top" | "bottom">,
  row: Pick<DOMRect, "top" | "bottom">
) {
  if (row.top < view.top) return row.top - view.top;
  return Math.max(0, row.bottom - view.bottom);
}

export function QuoteScroll({
  children,
  order,
  symbols,
}: {
  children: ReactNode;
  order?: QuoteOrder;
  symbols?: string[];
}) {
  const active = useTerminalStore((s) => s.activeSymbol);
  const list = useTerminalStore((s) => {
    const options = s.listControls;
    return [
      "stocks",
      s.chartLayoutMode,
      s.leftTab,
      s.leftTab === "mainline"
        ? s.mainlineLevel
        : s.leftTab === "hot"
          ? options.source
          : s.leftTab === "watchlist"
            ? options.group
            : s.leftTab === "auction"
              ? options.mode + options.broken
              : "",
    ].join("/");
  });
  const { element: ref, restored } = useScrollPlace(list, active);
  const sorting = order ? order.metric + "/" + String(order.ascending) : "";
  const previousOrder = useRef(sorting);
  const { trends } = useTerminalStore(currentQuoteFields);
  const loaded = !!symbols?.length;
  // A visible selection follows geometry changes. A deliberate scroll away, a
  // restored reading position or a price-only reorder must not yank the list back.
  useLayoutEffect(() => {
    const view = ref.current;
    const sorted = previousOrder.current !== sorting;
    previousOrder.current = sorting;
    const row = view?.querySelector('[data-stock-symbol][aria-current="true"]');
    if (!view || !row) return;
    const offset = () => quoteScrollDelta(view.getBoundingClientRect(), row.getBoundingClientRect());
    const reveal = () => {
      const delta = offset();
      if (Math.abs(delta) > 0.5) view.scrollTop += Math.sign(delta) * Math.ceil(Math.abs(delta));
    };
    let height = view.clientHeight;
    let width = view.clientWidth;
    let rowHeight = row.getBoundingClientRect().height;
    if (!restored.current || sorted) reveal();
    let following = !height || Math.abs(offset()) <= 1;
    const onScroll = () => {
      if (
        height &&
        height === view.clientHeight &&
        width === view.clientWidth &&
        rowHeight === row.getBoundingClientRect().height
      )
        following = Math.abs(offset()) <= 1;
    };
    const observer = new ResizeObserver(() => {
      const next = row.getBoundingClientRect().height;
      if (height === view.clientHeight && width === view.clientWidth && next === rowHeight) return;
      height = view.clientHeight;
      width = view.clientWidth;
      rowHeight = next;
      if (height && width && next && following) reveal();
    });
    observer.observe(view);
    observer.observe(row);
    view.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      observer.disconnect();
      view.removeEventListener("scroll", onScroll);
    };
  }, [active, sorting, loaded, list, ref, restored]);
  return (
    <div ref={ref} className="desk-scroll min-h-0 flex-1 overflow-y-auto overflow-x-hidden">
      <TrendRows symbols={trends === false ? undefined : symbols}>{children}</TrendRows>
    </div>
  );
}

export function ListMessage({
  title,
  children,
  pending,
  error,
  retry,
}: {
  title: string;
  children?: ReactNode;
  pending?: boolean;
  error?: boolean;
  retry?: () => void;
}) {
  if (pending) return <TableRowsSkeleton rows={8} cols={3} />;
  return (
    <div className="space-y-2 px-4 py-10 text-center text-xs leading-relaxed text-ink2" role="status">
      <div className="text-[13px] font-semibold text-ink1">{error ? "行情暂时无法加载" : title}</div>
      {!error && children}
      {retry && (
        <button
          type="button"
          onClick={retry}
          className="inline-flex items-center gap-1.5 rounded-md bg-optic/10 px-3 py-2 font-semibold text-optic hover:bg-optic/20"
        >
          <RefreshCw size={13} />
          重新加载
        </button>
      )}
    </div>
  );
}

export function FilterButton({
  active,
  children,
  onClick,
}: {
  active: boolean;
  children: ReactNode;
  onClick: () => void;
}) {
  return (
    <button type="button" onClick={onClick} aria-pressed={active} className="desk-button">
      {children}
    </button>
  );
}
