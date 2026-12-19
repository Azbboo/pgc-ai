import { useEffect, useRef } from "react";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { TodayPlanRow } from "./TodayPlanRow";
import { filters, orders, type Filter, type Item, type Order, type Save } from "./model";
import css from "./Plan.module.css";

export function TodayPlanListPane({ rows, selected, select, filter, setFilter, order, setOrder, save, busy }: {
  rows: Item[]; selected?: string; select: (s: string) => void;
  filter: Filter; setFilter: (f: Filter) => void; order: Order; setOrder: (o: Order) => void;
  save: Save; busy: boolean;
}) {
  const list = useRef<HTMLUListElement>(null);
  useEffect(() => {
    list.current?.querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest" });
  }, [selected, order, filter]);
  return (
    <aside className={css.listPane} aria-label="预案列表">
      <div className={css.listTitle}>
        <strong>今日清单 <span className="font-mono-num">{rows.length}</span></strong>
        <small className="hidden lg:block">↑ ↓ 切股</small>
        <PrecisionSelect<Order> aria-label="预案排序" options={orders} value={order} onChange={setOrder}/>
      </div>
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
          select={select} save={save} busy={busy} />)}
        {!rows.length && <li className={css.empty}>
          {filter === "all" ? "还没有预案。搜索股票，或从 09:25 竞价导入。" : "暂无符合条件的股票"}
        </li>}
      </ul>
    </aside>
  );
}
