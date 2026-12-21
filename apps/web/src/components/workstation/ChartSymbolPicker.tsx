"use client";

import { composing } from "@/lib/composition";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";

type Props = { onPick: (symbol: string) => void; label: string };

/** Mounted outside the chart's clipped canvas so all search results can be reached. */
export function ChartSymbolPicker({ onPick, label }: Props) {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const list = useId();
  const keyword = input.trim();
  const results = useQuery({
    queryKey: ["chart-search", query],
    queryFn: () => api.marketSearch(query, 8),
    enabled: open && query === keyword,
    staleTime: 15_000,
    retry: false,
  });
  const hits = keyword === query ? (results.data ?? []) : [];
  const selected = hits[index];
  const waiting = keyword !== query || results.isPending;
  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => setQuery(keyword), 100);
    return () => window.clearTimeout(timer);
  }, [open, keyword]);
  useLayoutEffect(() => {
    if (!open) return;
    const align = () => {
      const box = button.current?.getBoundingClientRect();
      const panel = pop.current;
      if (!box || !panel) return;
      const room = window.innerHeight - box.bottom;
      const below = room > 300 || room >= box.top;
      panel.style.left =
        Math.max(8, Math.min(window.innerWidth - panel.offsetWidth - 8, box.right - panel.offsetWidth)) +
        "px";
      panel.style.maxHeight = Math.max(116, (below ? room : box.top) - 12) + "px";
      panel.style.top = below ? box.bottom + 4 + "px" : "auto";
      panel.style.bottom = below ? "auto" : window.innerHeight - box.top + 4 + "px";
    };
    const frame = window.requestAnimationFrame(align);
    window.addEventListener("resize", align);
    window.addEventListener("scroll", align, true);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("resize", align);
      window.removeEventListener("scroll", align, true);
    };
  }, [open]);
  useEffect(() => {
    if (open && selected) document.getElementById(list + "-" + index)?.scrollIntoView({ block: "nearest" });
  }, [open, index, list, selected]);
  function change(state: boolean) {
    setOpen(state);
    if (!state) {
      setInput("");
      setQuery("");
      setIndex(0);
    }
  }
  function choose(symbol: string) {
    onPick(symbol);
    change(false);
  }
  return (
    <Dialog.Root open={open} onOpenChange={change} modal={false}>
      <Dialog.Trigger
        ref={button}
        type="button"
        aria-label={label + "换股"}
        onClick={(e) => e.stopPropagation()}
        className="flex items-center gap-1 rounded-lg bg-subtle px-2 py-1 text-[11px] text-ink2 hover:text-optic"
      >
        <Search size={12} />
        换股
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Content
          ref={pop}
          onClick={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.stopPropagation()}
          onCloseAutoFocus={(e) => {
            e.preventDefault();
            button.current?.focus({ preventScroll: true });
          }}
          className="glass-surface fixed z-[118] flex max-h-[320px] w-[min(280px,calc(100vw-16px))] flex-col overflow-hidden rounded-card p-2 text-xs shadow-2xl"
        >
          <Dialog.Title className="sr-only">{label}换股</Dialog.Title>
          <Dialog.Description className="sr-only">
            输入代码、简称或拼音首字母，按方向键选择股票。
          </Dialog.Description>
          <div className="flex items-center gap-1">
            <input
              type="text"
              role="combobox"
              aria-label="查找对比股票"
              aria-controls={list}
              aria-expanded
              aria-autocomplete="list"
              aria-activedescendant={selected ? list + "-" + index : undefined}
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                setIndex(0);
              }}
              placeholder="代码、名称或拼音"
              className="h-9 min-w-0 flex-1 rounded-xl bg-subtle px-3 text-sm text-ink1"
              onKeyDown={(e) => {
                if (composing(e.nativeEvent) || !hits.length) return;
                if (e.key === "Enter" && selected) {
                  e.preventDefault();
                  choose(selected.symbol);
                }
                if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                  e.preventDefault();
                  setIndex((index + hits.length + (e.key === "ArrowDown" ? 1 : -1)) % hits.length);
                }
              }}
            />
            <Dialog.Close aria-label="关闭换股" className="rounded-xl p-2 text-ink2 hover:bg-subtle">
              <X size={15} />
            </Dialog.Close>
          </div>
          <div
            role="listbox"
            id={list}
            aria-label="对比股票"
            className="desk-scroll mt-1 min-h-0 overflow-auto"
          >
            {hits.map((hit, i) => (
              <button
                type="button"
                key={hit.symbol}
                id={list + "-" + i}
                role="option"
                aria-selected={i === index}
                tabIndex={-1}
                onClick={() => choose(hit.symbol)}
                className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left hover:bg-subtle aria-selected:bg-optic/15"
              >
                <strong className="truncate font-medium text-ink1">{hit.name}</strong>
                <span className="font-mono-num text-[11px] text-ink2">{hit.code}</span>
                <span
                  className={
                    "font-mono-num ml-auto " +
                    (!hit.chg ? "text-ink2" : hit.chg > 0 ? "text-up" : "text-down")
                  }
                >
                  {fmtPct(hit.chg)}
                </span>
              </button>
            ))}
          </div>
          {!hits.length && (
            <p role="status" className="p-3 text-ink2">
              {waiting ? "查找中…" : results.isError ? "查找暂不可用，请重试" : "没有匹配的股票"}
            </p>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
