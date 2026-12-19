"use client";

import { useRouter } from "next/navigation";
import { stocks } from "@/components/us/research/links";
import { useEffect, useRef, type KeyboardEvent } from "react";
import {
  ArrowUpRight,
  Bell,
  BookOpen,
  Columns2,
  Grid2x2,
  History,
  LineChart,
  NotebookPen,
  Plus,
  Sparkles,
  Star,
  type LucideIcon,
} from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useInTodayPlan, updateStockList, type StockList } from "@/lib/stockLists";
import { stockIntent } from "@/lib/stockIntents";
import { useTerminalStore } from "@/stores/useTerminalStore";

type Action = [string, LucideIcon, () => unknown, string?];

export function StockContextMenu() {
  const router = useRouter();
  const us = useTerminalStore((s) => s.marketMode === "US");
  const ctx = useTerminalStore((s) => s.stockContextMenu);
  const close = useTerminalStore((s) => s.closeStockContextMenu);
  const inWatch = useTerminalStore((s) => s.watchlistItems.some((w) => w.symbol === ctx?.symbol));
  const cache = useQueryClient();
  const inPlan = useInTodayPlan(ctx?.symbol?.toUpperCase() ?? "");
  const watchName = useTerminalStore((s) => s.watchlistItems.find((w) => w.symbol === ctx?.symbol)?.name);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch);
  const ref = useRef<HTMLDivElement>(null);
  const store = useTerminalStore.getState;
  const anchor = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!ctx) return;
    const el = ref.current;
    const prior = document.activeElement;
    anchor.current = prior instanceof HTMLElement ? prior : null;
    if (el) {
      const rect = el.getBoundingClientRect();
      el.style.left = Math.max(8, Math.min(ctx.x, window.innerWidth - rect.width - 8)) + "px";
      el.style.top = Math.max(8, Math.min(ctx.y, window.innerHeight - rect.height - 8)) + "px";
      el.querySelector("button")?.focus({ preventScroll: true });
    }
    const outside = (e: Event) => {
      if (e.target instanceof Node && !el?.contains(e.target)) close();
    };
    document.addEventListener("pointerdown", outside);
    window.addEventListener("scroll", outside, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("pointerdown", outside);
      window.removeEventListener("scroll", outside, true);
      window.removeEventListener("resize", close);
      if (
        prior instanceof HTMLElement &&
        prior.isConnected &&
        (document.activeElement === document.body || el?.contains(document.activeElement))
      )
        prior.focus({ preventScroll: true });
    };
  }, [ctx, close]);

  if (!ctx) return null;
  const symbol = ctx.symbol.toUpperCase();
  const name = ctx.name || watchName || symbol.split(".")[0];
  const change = (kind: StockList) => updateStockList(kind, symbol, name, cache, inPlan);

  function move(e: KeyboardEvent) {
    const options = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>("button"));
    const pos = options.indexOf(document.activeElement as HTMLButtonElement);
    if (e.key === "Tab") {
      close();
      return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close();
      return;
    }
    const index = (
      {
        ArrowDown: (pos + 1) % options.length,
        ArrowUp: (pos - 1 + options.length) % options.length,
        Home: 0,
        End: options.length - 1,
      } as Record<string, number>
    )[e.key];
    if (index != null) {
      e.preventDefault();
      e.stopPropagation();
      options[index]?.focus();
    }
  }

  const main: Action[] = [
    [
      "原位快览",
      LineChart,
      () => {
        anchor.current?.focus({ preventScroll: true });
        store().openQuickView(symbol, ctx.queue);
      },
    ],
    ["进入实盘看盘", ArrowUpRight, () => stockIntent("view", symbol)],
    ["打开个股研究", BookOpen, () => stockIntent("research", symbol)],
    ["设为对比股", Columns2, () => stockIntent("compare", symbol)],
    ["加入四股同看", Grid2x2, () => store().loadIntoQuad(symbol, undefined, true)],
    ["用此股练盘", History, () => store().openDrillModal({ symbol, mode: "target" })],
  ];
  const abroad: Action[] = [main[0]];
  if (ctx.queue?.items.some((item) => item.symbol === symbol && item.usAccess === "core")) {
    abroad.push(
      ["正股行情", ArrowUpRight, () => router.push(stocks("chart", symbol))],
      [
        "查看期权链",
        Columns2,
        () => {
          store().setUsSelectedSymbol(symbol);
          store().setActiveView("us_options");
        },
      ],
      ["财报研究", BookOpen, () => router.push(stocks("financials", symbol))]
    );
  }
  abroad.push(
    ["证券目录", BookOpen, () => router.push(stocks("directory", symbol))],
    ["查产业关联", Grid2x2, () => router.push(stocks("world", symbol))]
  );
  const personal: Action[] = [
    [inWatch ? "移出我的自选" : "加入我的自选", Star, () => change("watch"), inWatch ? "text-gold" : ""],
    [inPlan ? "移出今日预案" : "加入今日预案", Plus, () => change("plan"), "text-optic"],
    ["制定正式预案", NotebookPen, () => stockIntent("plan", symbol)],
    ["设置盯盘提醒", Bell, () => stockIntent("alert", symbol)],
    ["打开个股副驾驶", Sparkles, () => store().openFullWatch(symbol, { rightTab: "copilot" })],
  ];
  return (
    <div
      ref={ref}
      role="menu"
      aria-label={name + "操作"}
      onKeyDown={move}
      style={{ left: ctx.x, top: ctx.y }}
      onContextMenu={(e) => e.preventDefault()}
      className="glass-surface fixed z-[110] max-h-[calc(100dvh-16px)] w-[min(220px,93vw)] overflow-y-auto rounded-xl p-1.5 text-xs shadow-2xl"
    >
      <div className="flex items-center justify-between gap-1 rounded-lg bg-subtle p-2">
        <strong className="truncate">{name}</strong>
        <span className="font-mono-num text-ink2">{symbol}</span>
      </div>
      {[us ? abroad : main, us || hidden ? [] : personal].map(
        (items, i) =>
          items.length > 0 && (
            <div
              key={i}
              role="group"
              aria-label={i ? "计划与研究" : "行情"}
              className={"pt-1 " + (i ? "mt-1 rounded-lg bg-optic/5 pb-1" : "")}
            >
              {items.map(([label, Icon, run, tone]) => (
                <button
                  key={label}
                  role="menuitem"
                  type="button"
                  tabIndex={-1}
                  onClick={() => {
                    close();
                    void run();
                  }}
                  className="flex min-h-8 w-full items-center gap-2 rounded-md px-2.5 text-left text-ink1 hover:bg-optic/10 focus-visible:bg-optic/15"
                >
                  <Icon size={14} className={tone || "text-optic"} />
                  {label}
                </button>
              ))}
            </div>
          )
      )}
    </div>
  );
}
