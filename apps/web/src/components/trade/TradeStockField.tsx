"use client";

import { composing } from "@/lib/composition";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { Stock } from "./journal";
import css from "./TradeDesk.module.css";

type Props = {
  seed?: Stock;
  value: string;
  change: (text: string) => void;
  pick: (row: Stock) => void;
};

export function TradeStockField({ seed, value, change, pick }: Props) {
  const id = useId();
  const list = useRef<HTMLDivElement>(null);
  const [term, setTerm] = useState("");
  const [focused, setFocused] = useState(false);
  const [cursor, setCursor] = useState(0);
  const searching = value.trim();
  const selected = seed && (seed.name === seed.symbol.split(".")[0] ? seed.symbol : seed.name + "  " + seed.symbol);
  const open = Boolean(focused && searching);
  useEffect(() => {
    const timer = window.setTimeout(() => setTerm(searching), 160);
    return () => window.clearTimeout(timer);
  }, [searching]);
  const matches = useQuery({
    queryKey: ["trade-symbol", term],
    queryFn: () => api.marketSearch(term, 6),
    enabled: open && !!term && term === searching,
    staleTime: 60_000,
    retry: false,
  });
  const busy = term !== searching || matches.isFetching;
  const rows = !busy && open && !matches.isError ? (matches.data ?? []) : [];
  const index = cursor < rows.length ? cursor : 0;
  useEffect(() => {
    list.current?.children[index]?.scrollIntoView({ block: "nearest" });
  }, [index, rows.length]);
  const select = (stock: Stock) => {
    change("");
    pick({ symbol: stock.symbol, name: stock.name });
  };
  return (
    <div
      className={css.stockField}
      data-selected={!!seed && !searching}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setFocused(false);
      }}
    >
      <label className={css.field}>
        股票
        <input
          type="search"
          role="combobox"
          autoComplete="off"
          spellCheck={false}
          aria-label={seed ? "股票，已选" + seed.name : "股票"}
          aria-expanded={open}
          aria-autocomplete="list"
          aria-controls={open ? id : undefined}
          aria-activedescendant={rows.length ? id + "-" + index : undefined}
          value={value}
          onFocus={() => setFocused(true)}
          placeholder={selected || "输入代码、名称或拼音"}
          onChange={(e) => {
            change(e.target.value);
            setCursor(0);
            setFocused(true);
          }}
          onKeyDown={(e) => {
            if (composing(e.nativeEvent)) return;
            if (e.key === "Escape" && value) {
              e.stopPropagation();
              e.preventDefault();
              change("");
            } else if (e.key === "Enter") {
              e.preventDefault();
              if (!e.repeat && rows[index]) select(rows[index]);
            } else if (rows.length && ["ArrowUp", "ArrowDown"].includes(e.key)) {
              e.preventDefault();
              setCursor((index + (e.key === "ArrowUp" ? -1 : 1) + rows.length) % rows.length);
            }
          }}
        />
      </label>
      {!searching && <Search size={15} />}
      {open && (
        <div id={id} ref={list} role="listbox" aria-label="选择成交股票" className={css.results}>
          {rows.length ? (
            rows.map((row, i) => (
              <button
                type="button"
                role="option"
                tabIndex={-1}
                aria-selected={i === index}
                id={id + "-" + i}
                key={row.symbol}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => select(row)}
              >
                {row.name}
                <span className="font-mono-num text-ink2">{row.code}</span>
              </button>
            ))
          ) : (
            <div className="p-2 text-ink2" role="option" aria-selected={false} aria-disabled="true">
              {busy ? "正在查找…" : matches.isError ? "搜索失败，请稍后再试" : "未找到股票"}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
