"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { domesticQuote, quoteTitle } from "@/lib/domesticQuote";
import { useQuoteClock } from "@/hooks/useQuoteClock";
import { poolLevels, hasPoolLevels, activePoolItem } from "@/lib/researchPoolLevels";
import Link from "next/link";
import { usePlans } from "@/components/trade/usePlans";
import { PlanButton } from "@/components/trade/PlanDialog";
import type { Plan } from "@/components/trade/journal";
import { useEffect } from "react";
import { Search, Star, X } from "lucide-react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { fmtPrice } from "@/lib/formatters";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { ResearchPoolItem } from "@/types/terminal";
import { cnSession } from "@/lib/domesticSession";
import { aucStrengthBadgeCls, buildAuctionTooltip } from "./LeftAuctionList";
import {
  BoardLabel,
  ListMessage,
  QuoteHeader,
  QuoteRow,
  QuoteScroll,
  type QuoteListProps,
} from "./QuoteList";
import { orderQuotes } from "./watchlistOrder";

function isPersonalOpeningWindow() {
  const { state, minute } = cnSession(new Date());
  return state === "trading" && minute >= 555 && minute <= 577;
}

// TerminalShell loads the personal lists on sign-in. Only poll during the opening auction.
function useOpeningQuotes(list: "watchlist" | "plan") {
  const accessToken = useAuthStore((s) => s.accessToken);

  useEffect(() => {
    if (!accessToken) return;
    let active = true;
    let busy = false;
    const timer = window.setInterval(async () => {
      if (!isPersonalOpeningWindow() || busy || document.hidden) return;
      busy = true;
      try {
        if (list === "watchlist") {
          const result = await api.getWatchlist(accessToken);
          if (active && useAuthStore.getState().accessToken === accessToken)
            useTerminalStore.getState().setWatchlist(result.groups, result.items);
        } else {
          const pool = await api.getResearchPool(accessToken);
          if (active && useAuthStore.getState().accessToken === accessToken)
            useTerminalStore.getState().setResearchPool(pool);
        }
      } catch {
        // Keep the last available opening quotes until the next refresh.
      } finally {
        busy = false;
      }
    }, 15_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [accessToken, list]);
}

function AuctionStrength({ item }: { item: Parameters<typeof buildAuctionTooltip>[0] }) {
  const latest = useTerminalStore((s) => s.rollingDays.at(-1)?.iso);
  const value = item.aucStrength;
  if (value == null || !Number.isFinite(value)) return null;
  return (
    <span
      title={buildAuctionTooltip(item)}
      className={`font-mono-num rounded px-1 text-[10px] shrink-0 ${isPersonalOpeningWindow() ? aucStrengthBadgeCls(value) : "bg-subtle/60 text-ink2"}`}
    >
      竞 {value}
      {item.auc_day && latest && item.auc_day < latest && item.auc_day !== item.quote_day ? " · " + item.auc_day.slice(5) : ""}
    </span>
  );
}

export function Watchlist({
  onSelect,
  order,
  onOrder,
  group,
  onGroup,
}: QuoteListProps & { group: string; onGroup: (group: string) => void }) {
  useOpeningQuotes("watchlist");
  const accessToken = useAuthStore((s) => s.accessToken);
  const latest = useTerminalStore((s) => s.rollingDays.at(-1)?.iso);
  const groups = useTerminalStore((s) => s.watchlistGroups);
  const watchlist = useTerminalStore((s) => s.watchlistItems);
  const openSearch = useTerminalStore((s) => s.setCommandPaletteOpen);
  const setLeftTab = useTerminalStore((s) => s.setLeftTab);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();
  const now = useQuoteClock();
  const ticks = useRealtimeTickStore((s) => s.liveTicks);
  const flashes = useRealtimeTickStore((s) => s.tickFlash);
  const selected = groups.includes(group) ? group : "全部";

  async function remove(symbol: string, name: string) {
    if (!accessToken) return openGuestAuthGate("登录后可编辑和管理个人自选股列表");
    try {
      const result = await api.removeWatchlist(accessToken, symbol);
      if (useAuthStore.getState().accessToken !== accessToken) return;
      useTerminalStore.getState().setWatchlist(result.groups, result.items);
      pushToast({ title: `已从自选移出${name}`, tone: "info" });
    } catch {
      pushToast({ title: "移除自选失败，请稍后重试", tone: "danger" });
    }
  }

  if (!accessToken) {
    return (
      <QuoteScroll>
        <ListMessage title="登录后同步自选股">
          <p>登录后可按分组管理自选股，在不同设备上查看盯盘提醒。</p>
          <div className="flex flex-wrap justify-center gap-2 pt-2">
            <button
              type="button"
              onClick={() => openGuestAuthGate("登录后可创建和同步个人自选分组")}
              className="inline-flex items-center gap-1.5 rounded-md bg-optic/15 px-3 py-2 font-semibold text-optic hover:bg-optic/20"
            >
              <Star size={13} />
              立即登录
            </button>
            <button
              type="button"
              onClick={() => setLeftTab("strong")}
              className="rounded-md bg-subtle px-3 py-2 text-ink1 hover:text-optic"
            >
              看强势股
            </button>
          </div>
        </ListMessage>
      </QuoteScroll>
    );
  }

  const rows = orderQuotes(
    watchlist
      .filter((item) => selected === "全部" || item.group_name === selected)
      .map((item) => {
        const symbol = item.symbol.toUpperCase();
        const quote = domesticQuote(
          symbol,
          { day: item.quote_day, price: item.price, change: item.chg },
          ticks[symbol],
          now
        );
        return {
          item,
          symbol,
          quote,
          price: quote.price,
          change: quote.change,
          strength: item.aucStrength,
        };
      }),
    order
  );

  return (
    <>
      <div className="flex shrink-0 items-center justify-between gap-2 px-2 py-1.5 text-xs">
        <PrecisionSelect
          aria-label="自选分组"
          value={selected}
          options={Array.from(new Set(["全部", ...groups]), (g) => [g, g] as const)}
          onChange={onGroup}
          className="bg-subtle !text-ink1"
        />
        <button
          type="button"
          onClick={() => openSearch(true)}
          className="inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-1.5 text-optic hover:bg-subtle"
        >
          <Search size={13} />
          搜股
        </button>
      </div>
      <QuoteHeader trends order={order} onOrder={onOrder} leading={[["strength", "竞价强度"]]} />
      <QuoteScroll symbols={rows.map((row) => row.item.symbol)} key={selected} order={order}>
        {!rows.length && (
          <ListMessage title="这个分组还没有股票">
            <p>搜索股票代码、名称或拼音，选中后点击「加自选」。</p>
            <button
              type="button"
              onClick={() => openSearch(true)}
              className="rounded-md bg-optic/10 px-3 py-2 font-semibold text-optic"
            >
              搜股加入自选
            </button>
          </ListMessage>
        )}
        {rows.map(({ item, symbol, price, change, quote }) => (
          <div key={symbol} className="group relative">
            <QuoteRow
              symbol={symbol}
              name={item.name}
              onSelect={onSelect}
              price={price}
              flash={quote.current ? flashes[symbol] : undefined}
              title={item.name + " · " + quoteTitle(quote) + (item.auc_day ? " · 竞价 " + item.auc_day : "")}
              change={change}
              badge={
                quote.day === item.quote_day &&
                !quote.current &&
                item.boards >= 2 && <BoardLabel boards={item.boards} />
              }
            >
              <span className="font-mono-num">{item.code}</span>
              {item.industry && <span className="truncate">· {item.industry}</span>}
              {!quote.current && latest && quote.day && quote.day < latest && (
                <time className="font-mono-num shrink-0 text-gold" title={quoteTitle(quote)} dateTime={quote.day}>
                  {quote.stamp}
                </time>
              )}
              <AuctionStrength item={item} />
              {item.starter && (
                <span className="shrink-0 text-ink2" title="初始示例，不占个人自选名额">
                  示例
                </span>
              )}
            </QuoteRow>
            <button
              type="button"
              onClick={() => void remove(symbol, item.name)}
              data-watchlist-remove
              title="移出自选"
              aria-label={`将${item.name}移出自选`}
              className="absolute bottom-1 right-1.5 rounded p-1.5 text-ink2 hover:bg-subtle hover:text-statusDanger lg:opacity-0 lg:focus-visible:opacity-100 lg:group-hover:opacity-100"
            >
              <X size={13} />
            </button>
          </div>
        ))}
      </QuoteScroll>
    </>
  );
}

export function PlanList({ onSelect, order, onOrder }: QuoteListProps) {
  useOpeningQuotes("plan");
  const all = useTerminalStore((s) => s.researchPool);
  const pool = all.filter(activePoolItem);
  const pending = all.filter((p) => p.plan_status === "AI_PENDING").length;
  const now = useQuoteClock();
  const ticks = useRealtimeTickStore((s) => s.liveTicks);
  const setCustomPrices = useTerminalStore((s) => s.setCustomPrices);
  const setActiveView = useTerminalStore((s) => s.setActiveView);

  const plans = usePlans();
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const active = useTerminalStore((s) => s.activeSymbol);
  if (hidden) return <ListMessage title="交易隐私遮挡中">关闭遮挡后可查看个人计划。</ListMessage>;

  function plot(item: Plan) {
    const terminal = useTerminalStore.getState();
    terminal.openFullWatch(item.symbol, { layoutMode: "single" });
    terminal.setKlinePeriod("day");
    terminal.setKlineAdjustMode("none");
    terminal.setChartPlan(item.id);
  }

  function selectPlan(item: ResearchPoolItem) {
    useTerminalStore.getState().setChartPlan(null);
    const levels = poolLevels(item);
    if (levels) setCustomPrices({ ...levels, pinned: true });
    onSelect(item.symbol);
  }

  const extra = (plans.data ?? []).filter(
    (p) => !p.id.startsWith("pool:") || !pool.some((item) => p.id === "pool:" + item.pool_id)
  );
  const more = extra.map((item) => {
    const quote = domesticQuote(item.symbol, item.quote ?? {}, ticks[item.symbol.toUpperCase()], now);
    return { item, quote, price: quote.price, change: quote.change, strength: null };
  });
  const rows = orderQuotes(
    [
      ...more,
      ...pool.map((item) => {
        const base = {
          day: item.ai_summary.trade_date,
          price: item.ai_summary.price,
          change: item.ai_summary.pct_chg,
        };
        const quote = domesticQuote(item.symbol, base, ticks[item.symbol.toUpperCase()], now);
        return {
          item,
          quote,
          price: quote.price,
          change: quote.change,
          strength: item.auc_strength,
        };
      }),
    ],
    order
  );

  return (
    <>
      <div className="flex items-center gap-2 px-2 pt-1 text-xs">
        <PlanButton symbol={active}>制定预案</PlanButton>
        {pending > 0 && (
          <Link className="desk-button !text-gold" href="/screener?mode=radar&pool=check">
            待核对 {pending}
          </Link>
        )}
        <Link className="desk-button ml-auto" href="/trade?tab=plans">
          计划管理 →
        </Link>
      </div>
      {plans.isError && (
        <button className="desk-button" onClick={() => void plans.refetch()}>
          预案未载入，重试
        </button>
      )}
      <QuoteHeader trends order={order} onOrder={onOrder} leading={[["strength", "竞价强度"]]} />
      <QuoteScroll symbols={rows.map((row) => row.item.symbol)} order={order}>
        {!rows.length && plans.isFetching && <p className="p-3 text-xs text-ink2">读取计划中…</p>}
        {!rows.length && !plans.isFetching && (
          <ListMessage title="暂无交易计划">
            <p>从选股或复盘页加入股票，点选后即可在主图查看低吸区和止损价。</p>
            <button
              type="button"
              onClick={() => setActiveView("screener")}
              className="rounded-md bg-optic/10 px-3 py-2 font-semibold text-optic hover:bg-optic/20"
            >
              前往选股入池
            </button>
          </ListMessage>
        )}
        {rows.map(({ item, price, change, quote }) => {
          if ("id" in item)
            return (
              <QuoteRow
                key={item.id}
                symbol={item.symbol}
                name={item.name}
                price={price}
                change={change}
                title={item.goal + " · " + quoteTitle(quote) + " · 在不复权日线查看"}
                onSelect={() => plot(item)}
                badge={<span className="shrink-0 text-[11px] text-optic">{item.book ? "预案" : "复盘"}</span>}
              >
                <span className="flex min-w-0 flex-1 items-center gap-1">
                  <span className="min-w-0 flex-1 truncate">
                    {item.book?.terms.scenarios[item.book.terms.primary]?.label ?? item.source}
                  </span>
                  <span className="text-ink2">
                    {quote.stamp + " "}
                    {item.status}
                  </span>
                </span>
              </QuoteRow>
            );
          const ready = hasPoolLevels(item);
          const inSweet =
            ready && !!price && price > 0 && price >= item.strike_low && price <= item.strike_high;
          const { stop: defense, conflict } = poolLevels(item) ?? {};
          const nearStop = ready && !!price && price > 0 && defense && price <= defense * 1.015;
          return (
            <QuoteRow
              key={item.pool_id}
              title={quoteTitle(quote)}
              symbol={item.symbol}
              name={item.name}
              price={price}
              change={change}
              onSelect={() => selectPlan(item)}
              badge={
                <span className="shrink-0 text-[11px] text-gold">
                  {item.ai_grade === "PENDING"
                    ? "待行情"
                    : item.ai_grade === "AVOID"
                      ? "规避"
                      : item.ai_grade}
                </span>
              }
            >
              <span className="flex flex-1 flex-wrap items-center gap-x-2 gap-y-1">
                {ready ? (
                  <>
                    <span className="font-mono-num text-gold">
                      吸 {fmtPrice(item.strike_low)}~{fmtPrice(item.strike_high)}
                    </span>
                    <span
                      className={`font-mono-num ml-auto ${conflict ? "text-gold" : nearStop ? "text-down" : inSweet ? "text-gold" : ""}`}
                    >
                      {conflict
                        ? "区间待核"
                        : nearStop
                          ? "接近止损"
                          : inSweet
                            ? "进入低吸区"
                            : `损 ${fmtPrice(defense ?? null)}`}
                    </span>
                  </>
                ) : (
                  <span className="truncate text-ink2">{item.ai_summary.why_watch}</span>
                )}
                <AuctionStrength
                  item={{
                    auc_day: item.auc_day,
                    quote_day: quote.day,
                    aucStrength: item.auc_strength,
                    aucSignal: item.auc_signal,
                    aucPct: item.auc_pct,
                    aucAmtYi: item.auc_amt_yi,
                    aucVolRatio: item.auc_vol_ratio,
                  }}
                />
                <span className="font-mono-num">{quote.stamp}</span>
                {(item.planned_pct ?? 0) > 0 && <span className="font-mono-num">{item.planned_pct}%仓</span>}
              </span>
            </QuoteRow>
          );
        })}
      </QuoteScroll>
    </>
  );
}
