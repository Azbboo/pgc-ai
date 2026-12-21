"use client";

import { isPersonalObservation } from "@/lib/researchPoolLevels";

import { useEffect, useRef, type KeyboardEvent } from "react";
import { hasSessionHint, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { LeftPaneTab } from "@/types/terminal";
import { LeftAuctionList } from "./LeftAuctionList";
import { LeftMainlineTab } from "./LeftMainlineTab";
import { usePlans } from "@/components/trade/usePlans";
import { PlanList, Watchlist } from "./LeftPersonalLists";
import { HotList, StrongList } from "./LeftRankings";
import type { QuoteOrder } from "./watchlistOrder";
import styles from "./QuoteList.module.css";

const tabs: [LeftPaneTab, string][] = [
  ["watchlist", "自选"],
  ["plan", "计划"],
  ["mainline", "主线"],
  ["strong", "强势"],
  ["auction", "竞价"],
  ["hot", "人气"],
];

function navigateTabs(event: KeyboardEvent<HTMLDivElement>) {
  const buttons = Array.from(event.currentTarget.querySelectorAll("button"));
  const current = buttons.indexOf(event.target as HTMLButtonElement);
  if (current === -1) return;
  const actions: Record<string, number> = {
    ArrowLeft: (current - 1 + buttons.length) % buttons.length,
    ArrowRight: (current + 1) % buttons.length,
    Home: 0,
    End: buttons.length - 1,
  };
  const next = buttons[actions[event.key]];
  if (!next) return;
  event.preventDefault();
  next.focus();
  next.click();
}

export function LeftWatchlistPane() {
  const leftTab = useTerminalStore((s) => s.leftTab);
  const setLeftTab = useTerminalStore((s) => s.setLeftTab);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const plans = usePlans();
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const pool = useTerminalStore((s) => s.researchPool);
  const planCount = hidden
    ? 0
    : new Set([...pool.filter(isPersonalObservation), ...(plans.data ?? [])].map((i) => i.symbol)).size;
  const { orders, group, source, mode, broken } = useTerminalStore((s) => s.listControls);
  const update = useTerminalStore((s) => s.setListControls);
  const initialized = useRef(false);

  // Let a returning account hydrate its own lists. New guests start on the public leaderboard.
  useEffect(() => {
    if (initialized.current) return;
    initialized.current = true;
    if (leftTab === "watchlist" && !useAuthStore.getState().accessToken && !hasSessionHint()) {
      setLeftTab("strong");
    }
  }, [leftTab, setLeftTab]);

  const listProps = {
    order: orders[leftTab] ?? null,
    onOrder: (order: QuoteOrder) => update({ orders: { ...orders, [leftTab]: order } }),
    onSelect: (symbol: string) => selectStock(symbol, false),
  };

  return (
    <aside aria-label="个股列表" className={`${styles.pane} flex h-full min-h-0 w-full flex-col bg-panel`}>
      <div
        role="tablist"
        aria-label="个股分类"
        onKeyDown={navigateTabs}
        className="grid h-9 shrink-0 grid-cols-6 gap-0.5 border-b border-hairline px-1"
      >
        {tabs.map(([id, label]) => (
          <button
            type="button"
            key={id}
            role="tab"
            id={`stocks-${id}`}
            aria-controls="stock-list"
            aria-selected={leftTab === id}
            tabIndex={leftTab === id ? 0 : -1}
            title={id === "plan" && planCount > 0 ? `交易计划共 ${planCount} 只` : undefined}
            onClick={() => setLeftTab(id)}
            className={`${styles.tab} relative text-[13px] font-medium transition-colors ${
              leftTab === id ? "font-semibold text-optic" : "text-ink2 hover:text-ink1"
            }`}
          >
            {label}
            {id === "plan" && planCount > 0 && (
              <span className="absolute right-0.5 top-2 h-1.5 w-1.5 rounded-full bg-gold" />
            )}
          </button>
        ))}
      </div>

      <div
        id="stock-list"
        role="tabpanel"
        aria-labelledby={`stocks-${leftTab}`}
        className="flex min-h-0 flex-1 flex-col"
      >
        {leftTab === "mainline" && <LeftMainlineTab />}
        {leftTab === "watchlist" && (
          <Watchlist {...listProps} group={group} onGroup={(group) => update({ group })} />
        )}
        {leftTab === "plan" && <PlanList {...listProps} />}
        {leftTab === "strong" && <StrongList {...listProps} />}
        {leftTab === "hot" && (
          <HotList {...listProps} source={source} setSource={(source) => update({ source })} />
        )}
        {leftTab === "auction" && (
          <LeftAuctionList
            {...listProps}
            mode={mode}
            setMode={(mode) => update({ mode })}
            broken={broken}
            setBroken={(broken) => update({ broken })}
          />
        )}
      </div>
      {leftTab !== "mainline" && leftTab !== "strong" && leftTab !== "watchlist" && (
        <div className="hidden shrink-0 items-center justify-between border-t border-hairline px-3 py-1 text-[11px] text-ink2 lg:flex">
          <span>↑ ↓ 翻股</span>
          {leftTab === "plan" && !hidden && planCount > 0 && <span className="font-mono-num">{planCount} 只</span>}
        </div>
      )}
    </aside>
  );
}
