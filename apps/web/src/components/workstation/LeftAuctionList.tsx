"use client";

import Link from "next/link";
import { cnSession } from "@/lib/domesticSession";
import { useAuctionPlan } from "@/components/screener/useAuctionPlan";
import { shanghaiDay } from "@/components/screener/auctionPlan";
import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { AuctionCandidateItem, AuctionScanItem, BrokenBoardAuctionItem } from "@/types/terminal";
import {
  FilterButton,
  ListMessage,
  QuoteHeader,
  QuoteRow,
  QuoteScroll,
  type QuoteListProps,
} from "./QuoteList";
import { orderQuotes } from "./watchlistOrder";
import styles from "./QuoteList.module.css";

export function aucStrengthBadgeCls(score: number): string {
  if (score >= 80) return "bg-up/15 text-up font-bold";
  if (score >= 65) return "bg-gold/15 text-gold font-semibold";
  if (score >= 45) return "bg-subtle text-ink2";
  return "bg-down/15 text-down font-semibold";
}

export function buildAuctionTooltip(item: {
  quote_day?: string | null;
  auc_day?: string | null;
  tradeDate?: string | null;
  aucStrength?: number | null;
  aucSignal?: string | null;
  aucPct?: number | null;
  aucAmtYi?: number | null;
  aucVolRatio?: number | null;
  aucPrevVolPct?: number | null;
}): string {
  const parts: string[] = [];
  if (item.auc_day || item.tradeDate) parts.push((item.auc_day || item.tradeDate) + " 竞价");
  if (item.aucStrength != null && Number.isFinite(item.aucStrength)) {
    parts.push(`竞价强度 ${item.aucStrength} 分${item.aucSignal ? `（${item.aucSignal}）` : ""}`);
  }
  if (item.aucPct != null && Number.isFinite(item.aucPct)) {
    parts.push(`竞价涨幅 ${fmtPct(item.aucPct)}`);
  }
  if (item.aucAmtYi != null && Number.isFinite(item.aucAmtYi)) {
    parts.push(`竞价额 ${item.aucAmtYi.toFixed(2)}亿`);
  }
  if (item.aucVolRatio != null && Number.isFinite(item.aucVolRatio)) {
    parts.push(`量比 ${item.aucVolRatio.toFixed(1)}倍`);
  }
  if (item.aucPrevVolPct != null && Number.isFinite(item.aucPrevVolPct) && item.aucPrevVolPct > 0) {
    parts.push(`占昨量 ${item.aucPrevVolPct.toFixed(1)}%`);
  }
  return parts.join(" · ");
}

/** Check whether Beijing time is inside CN A-share 09:15~09:27 call-auction live window. */
export function isCnAuctionWindow(): boolean {
  const { state, minute } = cnSession(new Date());
  return state === "trading" && minute >= 555 && minute <= 577;
}

function matrixTierBadge(tier: string): { label: string; cls: string } {
  if (tier === "CORE_MEAT" || tier === "S_PICK") return { label: "核心", cls: "bg-up/20 text-up" };
  if (tier === "A_PICK") return { label: "精选", cls: "bg-gold/20 text-gold" };
  if (tier === "HIGH_RISK" || tier === "REJECT") return { label: "规避", cls: "bg-down/15 text-down" };
  if (tier === "LOCKED_LIMIT") return { label: "一字", cls: "bg-gold/15 text-gold" };
  return { label: "观察", cls: "bg-subtle text-ink2" };
}

const auctionModes = [
  { id: "matrix", label: "精选" },
  { id: "all_strong", label: "强竞价" },
  { id: "broken_rebound", label: "断板反包" },
] as const;

export type AuctionMode = (typeof auctionModes)[number]["id"];
export type BrokenFilter = "selected" | "all";

function matrixRow(item: AuctionCandidateItem) {
  return {
    symbol: item.symbol,
    name: item.name,
    price: item.m_price,
    change: item.auc_pct_chg,
    strength: Number.isFinite(item.dual_ai_prob) ? item.dual_ai_prob : item.hunter_score,
    tier: matrixTierBadge(item.verdict_tier),
    amount: item.auc_amt_yi,
    details: [item.sector_name, item.strategy_labels[0]].filter(Boolean).join(" · "),
    flags: [],
    tooltip: buildAuctionTooltip({
      aucStrength: item.hunter_score,
      aucSignal: item.strategy_labels[0],
      aucPct: item.auc_pct_chg,
      aucAmtYi: item.auc_amt_yi,
      aucVolRatio: item.auc_vol_ratio,
      aucPrevVolPct: item.auc_to_pre_vol_pct,
    }),
  };
}

function auctionRow(item: BrokenBoardAuctionItem | AuctionScanItem) {
  const broken = "grade" in item;
  return {
    symbol: item.symbol,
    name: item.name,
    price: item.matchPrice,
    change: item.aucPct,
    strength: item.aucStrength,
    tier: broken ? { label: item.grade, cls: "bg-subtle text-ink1" } : null,
    amount: item.aucAmtYi,
    details: broken ? item.shapeTag : item.signal,
    flags: broken ? item.riskFlags : [],
    tooltip: buildAuctionTooltip({ ...item, aucSignal: item.signal }),
  };
}

type AuctionRow = ReturnType<typeof auctionRow> | ReturnType<typeof matrixRow>;

async function getAuctionRows(mode: AuctionMode, broken: BrokenFilter) {
  if (mode === "matrix") {
    const result = await callAuctionApi.getAuctionMatrix({ strategy: "all" });
    return {
      day: result.trade_date,
      stage: result.phase_label,
      rows: result.candidates.slice(0, 30).map(matrixRow) as AuctionRow[],
    };
  }
  const items =
    mode === "broken_rebound" ? (await api.brokenBoardAuction(broken)).items : await api.auctionScan();
  return { day: items[0]?.tradeDate || "", stage: "竞价记录", rows: items.map(auctionRow) as AuctionRow[] };
}

export function LeftAuctionList({
  mode,
  broken,
  setMode,
  setBroken,
  onSelect,
  order,
  onOrder,
}: QuoteListProps & {
  mode: AuctionMode;
  broken: BrokenFilter;
  setMode: (mode: AuctionMode) => void;
  setBroken: (filter: BrokenFilter) => void;
}) {
  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ["market", "auction-list", mode, broken],
    queryFn: () => getAuctionRows(mode, broken),
  });
  const day = data?.day || "";
  const history = Boolean(day && day !== shanghaiDay());
  const { book, plans } = useAuctionPlan(day, history, false);
  const rows = orderQuotes(data?.rows ?? [], order);
  const link = "/screener?mode=auction" + (history ? "&day=" + day : "");

  useEffect(() => {
    let previous = shanghaiDay();
    const check = (force = false) => {
      const day = shanghaiDay();
      if (document.visibilityState === "visible" && (force || isCnAuctionWindow() || day !== previous)) {
        previous = day;
        void refetch({ cancelRefetch: false });
      }
    };
    const resume = () => check(true);
    const timer = window.setInterval(() => check(), 15_000);
    document.addEventListener("visibilitychange", resume);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [refetch]);

  return (
    <>
      <div className="flex shrink-0 flex-col gap-1 border-b border-hairline p-1.5">
        <div className="flex flex-wrap items-center justify-between">
          {auctionModes.map(({ id, label }) => (
            <FilterButton key={id} active={mode === id} onClick={() => setMode(id)}>
              {id === "matrix" && <span className="font-mono-num">09:25</span>}
              {label}
            </FilterButton>
          ))}
        </div>
        {mode === "broken_rebound" && (
          <div className="flex gap-1">
            <FilterButton active={broken === "selected"} onClick={() => setBroken("selected")}>
              精选
            </FilterButton>
            <FilterButton active={broken === "all"} onClick={() => setBroken("all")}>
              全部红开
            </FilterButton>
          </div>
        )}
      </div>
      <Link
        href={link}
        className="mx-1.5 mb-1.5 flex shrink-0 flex-col rounded-lg bg-optic/[0.07] px-2 py-1.5 text-[11px] text-ink2 hover:bg-optic/15"
      >
        <span className="flex items-center justify-between gap-1">
          <time className="font-mono-num">{day || "竞价记录待核"}</time>
          <span className="text-optic">核对计划 ↗</span>
        </span>
        <span>{isError ? "更新中断" : data?.stage}</span>
        {book && book.items.length > 0 && (
          <span>
            盘前 {book.items.length} 项 · 已核价 {book.checked} 项
          </span>
        )}
      </Link>
      <QuoteHeader auction order={order} onOrder={onOrder} leading={[["strength", "评分"]]} />
      <QuoteScroll key={mode + broken} order={order}>
        {!rows.length && (
          <ListMessage
            title={mode === "broken_rebound" ? "暂无符合条件的断板股" : "暂无符合条件的竞价股"}
            error={isError}
            pending={isPending}
            retry={() => void refetch()}
          >
            {mode === "broken_rebound" && broken === "selected" ? (
              <p>切到「全部红开」查看昨日断板、今日高开的股票。</p>
            ) : (
              <p>
                集合竞价期间每 15 秒刷新一次。
                <br />
                尚无入选股票时，也可查看盘前计划。
              </p>
            )}
          </ListMessage>
        )}
        {rows.map((row) => (
          <QuoteRow
            key={row.symbol}
            symbol={row.symbol}
            name={row.name}
            price={row.price}
            change={row.change}
            onSelect={onSelect}
            title={`${row.name}  ${row.details}\n${row.tooltip}`}
            badge={
              row.strength != null &&
              Number.isFinite(row.strength) && (
                <span
                  className={`font-mono-num shrink-0 rounded px-1 text-[10px] leading-4 ${aucStrengthBadgeCls(row.strength)}`}
                >
                  {Math.round(row.strength)}
                  <span className={styles.scoreUnit}>分</span>
                </span>
              )
            }
          >
            <span className="flex min-w-0 flex-1 items-center gap-1">
              {plans?.has(row.symbol) && <span className="font-semibold text-optic">计划内</span>}
              {row.tier && <span className={`rounded px-1 ${row.tier.cls}`}>{row.tier.label}</span>}
              <span className="min-w-0 flex-1">
                <span className="block truncate">{row.details}</span>
                {row.flags.length > 0 && (
                  <span className="block text-purpleWarn">{row.flags.join("、")}</span>
                )}
              </span>
            </span>
            {row.amount > 0 && Number.isFinite(row.amount) && (
              <span className="font-mono-num shrink-0">{fmtPrice(row.amount)}亿</span>
            )}
          </QuoteRow>
        ))}
      </QuoteScroll>
    </>
  );
}
