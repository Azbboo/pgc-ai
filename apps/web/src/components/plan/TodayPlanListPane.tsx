import { useEffect, useRef } from "react";
import { PanelHeader } from "@/components/shared/PanelHeader";
import { EmptyState } from "@/components/shared/EmptyState";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { TodayPlanRow } from "./TodayPlanRow";
import { filters, orders, type Filter, type Item, type Order, type Save } from "./model";
import css from "./Plan.module.css";

export function TodayPlanListPane({ rows, selected, select, filter, setFilter, order, setOrder, save, busy, lockRemove = false }: {
  rows: Item[]; selected?: string; select: (s: string) => void;
  filter: Filter; setFilter: (f: Filter) => void; order: Order; setOrder: (o: Order) => void;
  save: Save; busy: boolean; lockRemove?: boolean;
}) {
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    list.current?.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest" });
  }, [selected, order, filter]);
  return (
    <aside className={css.listPane} aria-label="预案列表">
      <PanelHeader title="今日清单" count={rows.length} actions={
        <PrecisionSelect<Order> aria-label="预案排序" options={orders} value={order} onChange={setOrder}/>
      } />
      <div role="group" aria-label="预案筛选" className={css.filters}>
        {filters.map(([id, label]) => <button key={id} aria-pressed={filter === id}
          onClick={() => setFilter(id)}>{label}</button>)}
      </div>
      <ul className={css.list} ref={list} onKeyDown={(e) => {
        if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
        e.preventDefault();
        e.stopPropagation();
        const i = rows.findIndex((r) => r.symbol === selected);
        const next = Math.max(0, Math.min(rows.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)));
        const symbol = rows[next]?.symbol;
        if (symbol) {
          select(symbol);
          e.currentTarget.querySelectorAll<HTMLButtonElement>("[data-plan-symbol]")[next]?.focus();
        }
      }}>
        {rows.map((row) => <TodayPlanRow key={row.symbol} row={row} selected={row.symbol === selected}
          select={select} save={save} busy={busy} lockRemove={lockRemove} />)}
        {!rows.length && <li className={css.empty}>
          <EmptyState title={filter === "all" ? "暂无今日预案" : "暂无符合条件的股票"}
            action={filter !== "all" ? <button onClick={() => setFilter("all")}>查看全部</button> : undefined} />
        </li>}
      </ul>
    </aside>
  );
}
