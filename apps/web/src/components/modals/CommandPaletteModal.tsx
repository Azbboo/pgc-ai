"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  Clock,
  Flame,
  LayoutGrid,
  Moon,
  Search,
  Star,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { MarketSearchHit } from "@/types/terminal";
import { buildCnPaletteCommands, type PaletteCommand } from "./commandPaletteCommands";
import { CommandIcon } from "./CommandPaletteIcon";
import { CommandPaletteUsView } from "./CommandPaletteUsView";

type FlatRow =
  | { kind: "stock"; key: string; hit: MarketSearchHit }
  | { kind: "recent"; key: string; symbol: string; name?: string }
  | { kind: "cmd"; key: string; cmd: PaletteCommand };

export function CommandPaletteModal() {
  const marketMode = useTerminalStore((s) => s.marketMode);
  const open = useTerminalStore((s) => s.commandPaletteOpen);
  const setOpen = useTerminalStore((s) => s.setCommandPaletteOpen);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const loadIntoQuad = useTerminalStore((s) => s.loadIntoQuad);
  const setMarketMode = useTerminalStore((s) => s.setMarketMode);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const setReviewLeftTab = useTerminalStore((s) => s.setReviewLeftTab);
  const setReviewRightTab = useTerminalStore((s) => s.setReviewRightTab);
  const toggleReviewRight = useTerminalStore((s) => s.toggleReviewRight);
  const setChartLayoutMode = useTerminalStore((s) => s.setChartLayoutMode);
  const toggleFocusMode = useTerminalStore((s) => s.toggleFocusMode);
  const toggleVisualStyle = useTerminalStore((s) => s.toggleVisualStyle);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const setShortcutsHelpOpen = useTerminalStore((s) => s.setShortcutsHelpOpen);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const setShowRiskSandbox = useTerminalStore((s) => s.setShowRiskSandbox);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const recentSymbols = useTerminalStore((s) => s.recentSymbols);
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<MarketSearchHit[]>([]);
  const [loading, setLoading] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const isUs = marketMode === "US";

  const commands = useMemo(
    () =>
      buildCnPaletteCommands({
        opticTheme,
        visualStyle,
        setMarketMode,
        setActiveView,
        setReviewLeftTab,
        setReviewRightTab,
        toggleReviewRight,
        setChartLayoutMode,
        setShowRiskSandbox,
        openDrillModal,
        toggleVisualStyle,
        toggleOpticTheme,
        toggleFocusMode,
        setShortcutsHelpOpen,
        pushToast,
      }),
    [
      opticTheme,
      visualStyle,
      setMarketMode,
      setActiveView,
      setReviewLeftTab,
      setReviewRightTab,
      toggleReviewRight,
      setChartLayoutMode,
      setShowRiskSandbox,
      openDrillModal,
      toggleVisualStyle,
      toggleOpticTheme,
      toggleFocusMode,
      setShortcutsHelpOpen,
      pushToast,
    ]
  );

  const prevOpenRef = useRef(false);

  useEffect(() => {
    if (open && !prevOpenRef.current) {
      prevOpenRef.current = true;
      setActiveIdx(0);
      const id = window.setTimeout(() => inputRef.current?.focus(), 20);
      return () => window.clearTimeout(id);
    }
    if (!open && prevOpenRef.current) {
      prevOpenRef.current = false;
      setQuery("");
    }
  }, [open]);

  useEffect(() => {
    if (!open || isUs) return;
    const q = query.trim();
    if (!q) {
      setHits([]);
      setLoading(false);
      return;
    }
    let alive = true;
    setLoading(true);
    const timer = window.setTimeout(() => {
      api
        .marketSearch(q, 10)
        .then((res) => {
          if (alive) setHits(res);
        })
        .catch(() => {
          if (alive) setHits([]);
        })
        .finally(() => {
          if (alive) setLoading(false);
        });
    }, 75);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [open, isUs, query]);

  const filteredCommands = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands.slice(0, 8);
    return commands.filter(
      (c) =>
        c.title.toLowerCase().includes(q) ||
        c.subtitle.toLowerCase().includes(q) ||
        c.keywords.toLowerCase().includes(q)
    );
  }, [commands, query]);

  const flatRows = useMemo<FlatRow[]>(() => {
    const rows: FlatRow[] = [];
    const q = query.trim();
    if (q) {
      for (const hit of hits) rows.push({ kind: "stock", key: `s-${hit.symbol}`, hit });
    } else {
      for (const r of recentSymbols.slice(0, 5)) {
        rows.push({ kind: "recent", key: `r-${r.symbol}`, symbol: r.symbol, name: r.name });
      }
    }
    for (const cmd of filteredCommands) rows.push({ kind: "cmd", key: `c-${cmd.id}`, cmd });
    return rows;
  }, [filteredCommands, hits, query, recentSymbols]);

  useEffect(() => {
    if (!isUs) setActiveIdx(0);
  }, [flatRows.length, query, isUs]);

  const executeRow = (row: FlatRow | undefined) => {
    if (!row) return;
    setOpen(false);
    if (row.kind === "stock") selectStock(row.hit.symbol, true);
    else if (row.kind === "recent") selectStock(row.symbol, true);
    else row.cmd.run();
  };

  const handleQuickStar = async (e: React.MouseEvent, sym: string, name: string) => {
    e.stopPropagation();
    if (!accessToken) {
      setOpen(false);
      redirectToLogin("登录后可同步和管理你的专属自选股");
      return;
    }
    const inWatch = watchlistItems.some((w) => w.symbol === sym);
    try {
      const res = inWatch
        ? await api.removeWatchlist(accessToken, sym)
        : await api.addWatchlist(accessToken, sym, "主线核心");
      setWatchlist(res.groups, res.items);
      pushToast({ title: inWatch ? `已移出自选：${name}` : `已加入自选：${name}`, tone: "success" });
    } catch (err) {
      pushToast({ title: "自选操作失败", description: String(err), tone: "danger" });
    }
  };

  const handleQuickQuad = (e: React.MouseEvent, sym: string, name: string) => {
    e.stopPropagation();
    setOpen(false);
    loadIntoQuad(sym, undefined, true);
    pushToast({ title: `已装入四宫格盯龙：${name}`, tone: "success" });
  };

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          onKeyDown={(e) => {
            if (isUs) return;
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setActiveIdx((i) => (flatRows.length > 0 ? (i + 1) % flatRows.length : 0));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setActiveIdx((i) =>
                flatRows.length > 0 ? (i - 1 + flatRows.length) % flatRows.length : 0
              );
            } else if (e.key === "Enter") {
              e.preventDefault();
              executeRow(flatRows[activeIdx]);
            }
          }}
          className="glass-surface pgc-pop-in fixed left-1/2 top-[11vh] z-50 flex max-h-[76vh] w-[min(640px,94vw)] -translate-x-1/2 flex-col overflow-hidden rounded-2xl border border-line-strong outline-none"
        >
          <Dialog.Title className="sr-only">{isUs ? "美股期权键盘精灵" : "游资键盘精灵"}</Dialog.Title>

          <div className="flex items-center gap-2.5 border-b border-hairline px-4 py-3">
            <Search className="h-4 w-4 shrink-0 text-optic" />
            <input
              ref={inputRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={
                isUs
                  ? "输入美股代码 / 中文名称（如 NVDA、SPY、英伟达），或输入指令如“雷达”“沙盘”..."
                  : "输入股票代码 / 中文简称 / 拼音（如 600519、gzmt），或输入指令如“一图”“四宫格”“磨砂”..."
              }
              className="w-full bg-transparent text-sm text-ink1 outline-none placeholder:text-ink2/65"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
                title="清空输入"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
            <span className="pgc-kbd shrink-0">ESC</span>
          </div>

          {isUs ? (
            <CommandPaletteUsView
              open={open}
              query={query}
              activeIdx={activeIdx}
              setActiveIdx={setActiveIdx}
              onClose={() => setOpen(false)}
            />
          ) : (
            <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
              {loading && query.trim() && hits.length === 0 && (
                <div className="py-6 text-center text-xs text-ink2">正在检索全市场 5,600+ A 股...</div>
              )}

              {!loading && flatRows.length === 0 && (
                <div className="py-8 text-center text-xs text-ink2">
                  未找到与「{query}」匹配的股票或操盘指令
                </div>
              )}

              {query.trim() && hits.length > 0 && (
                <div className="mb-2">
                  <div className="flex items-center justify-between px-2.5 py-1 text-[10.5px] font-semibold text-ink2">
                    <span className="flex items-center gap-1">
                      <Flame className="h-3 w-3 text-up" />
                      全市场个股匹配（回车即看）
                    </span>
                    <span>支持代码 / 拼音首字母</span>
                  </div>
                  <div className="space-y-0.5">
                    {hits.map((hit) => {
                      const rowIdx = flatRows.findIndex((r) => r.key === `s-${hit.symbol}`);
                      const selected = rowIdx === activeIdx;
                      const inWatch = watchlistItems.some((w) => w.symbol === hit.symbol);
                      return (
                        <div
                          key={hit.symbol}
                          onMouseEnter={() => setActiveIdx(rowIdx)}
                          onClick={() => executeRow(flatRows[rowIdx])}
                          className={`flex cursor-pointer items-center justify-between rounded-lg px-2.5 py-2 text-xs transition-colors ${
                            selected ? "bg-optic/15 text-ink1 ring-1 ring-optic/35" : "text-ink1 hover:bg-subtle/80"
                          }`}
                        >
                          <div className="flex min-w-0 items-center gap-2">
                            <span className="font-bold">{hit.name}</span>
                            <span className="font-mono-num text-[11px] text-ink2">{hit.code}</span>
                            {hit.industry && (
                              <span className="truncate rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                                {hit.industry}
                              </span>
                            )}
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            {hit.price !== null && (
                              <div className="font-mono-num flex items-center gap-1.5 text-[11.5px]">
                                <span className="text-ink1">{fmtPrice(hit.price)}</span>
                                <span className={`min-w-[54px] text-right font-semibold ${(hit.chg ?? 0) >= 0 ? "text-up" : "text-down"}`}>
                                  {fmtPct(hit.chg)}
                                </span>
                              </div>
                            )}
                            <button
                              type="button"
                              onClick={(e) => handleQuickQuad(e, hit.symbol, hit.name)}
                              title="装入四宫格盯龙台"
                              className="rounded p-1 text-ink2 hover:bg-panel hover:text-optic"
                            >
                              <LayoutGrid className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={(e) => handleQuickStar(e, hit.symbol, hit.name)}
                              title={inWatch ? "移出自选" : "加入自选"}
                              className={`rounded p-1 hover:bg-panel ${inWatch ? "text-gold" : "text-ink2 hover:text-gold"}`}
                            >
                              <Star className={`h-3.5 w-3.5 ${inWatch ? "fill-gold" : ""}`} />
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {!query.trim() && recentSymbols.length > 0 && (
                <div className="mb-2.5">
                  <div className="flex items-center justify-between px-2.5 py-1 text-[10.5px] font-semibold text-ink2">
                    <span className="flex items-center gap-1">
                      <Clock className="h-3 w-3 text-optic" />
                      最近看过的股票
                    </span>
                    <span>回车快返</span>
                  </div>
                  <div className="space-y-0.5">
                    {recentSymbols.slice(0, 5).map((r) => {
                      const rowIdx = flatRows.findIndex((row) => row.key === `r-${r.symbol}`);
                      const selected = rowIdx === activeIdx;
                      const wl = watchlistItems.find((w) => w.symbol === r.symbol);
                      const displayName = r.name || wl?.name || r.symbol.split(".")[0];
                      return (
                        <div
                          key={r.symbol}
                          onMouseEnter={() => setActiveIdx(rowIdx)}
                          onClick={() => executeRow(flatRows[rowIdx])}
                          className={`flex cursor-pointer items-center justify-between rounded-lg px-2.5 py-1.5 text-xs transition-colors ${
                            selected ? "bg-optic/15 text-ink1 ring-1 ring-optic/35" : "text-ink1 hover:bg-subtle/80"
                          }`}
                        >
                          <div className="flex items-center gap-2">
                            <span className="font-semibold">{displayName}</span>
                            <span className="font-mono-num text-[11px] text-ink2">{r.symbol}</span>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                setOpen(false);
                                openFullWatch(r.symbol);
                              }}
                              className="rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:border-optic/50 hover:text-optic"
                            >
                              全屏盯盘
                            </button>
                            <button
                              type="button"
                              onClick={(e) => handleQuickQuad(e, r.symbol, displayName)}
                              className="rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:border-gold/50 hover:text-gold"
                            >
                              装四宫格
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {filteredCommands.length > 0 && (
                <div>
                  <div className="px-2.5 py-1 text-[10.5px] font-semibold text-ink2">游资快捷指令与视图直达</div>
                  <div className="space-y-0.5">
                    {filteredCommands.map((cmd) => {
                      const rowIdx = flatRows.findIndex((row) => row.key === `c-${cmd.id}`);
                      const selected = rowIdx === activeIdx;
                      return (
                        <div
                          key={cmd.id}
                          onMouseEnter={() => setActiveIdx(rowIdx)}
                          onClick={() => executeRow(flatRows[rowIdx])}
                          className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs transition-colors ${
                            selected ? "bg-optic/15 text-ink1 ring-1 ring-optic/35" : "text-ink1 hover:bg-subtle/80"
                          }`}
                        >
                          <div className="flex min-w-0 items-center gap-2.5">
                            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-hairline bg-subtle/90">
                              {cmd.icon === "themeMode" && opticTheme === "daylight" ? (
                                <Moon className="h-3.5 w-3.5 text-optic" />
                              ) : (
                                <CommandIcon name={cmd.icon} />
                              )}
                            </div>
                            <div className="min-w-0">
                              <div className="truncate font-semibold">{cmd.title}</div>
                              <div className="truncate text-[10.5px] text-ink2">{cmd.subtitle}</div>
                            </div>
                          </div>
                          {cmd.shortcut && <span className="pgc-kbd shrink-0">{cmd.shortcut}</span>}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline bg-subtle/40 px-4 py-2 text-[10.5px] text-ink2">
            <div className="flex items-center gap-3">
              <span className="flex items-center gap-1">
                <span className="pgc-kbd">↑</span>
                <span className="pgc-kbd">↓</span> 移动
              </span>
              <span className="flex items-center gap-1">
                <span className="pgc-kbd">↵</span> 直达
              </span>
              <span className="flex items-center gap-1">
                <span className="pgc-kbd">{isUs ? "1-3" : "1-7"}</span> 切页
              </span>
              <span className="flex items-center gap-1">
                <span className="pgc-kbd">F</span> 专注看图
              </span>
            </div>
            <span className="text-optic/90">{isUs ? "PGC 美股期权精灵" : "PGC 游资键盘精灵"}</span>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
