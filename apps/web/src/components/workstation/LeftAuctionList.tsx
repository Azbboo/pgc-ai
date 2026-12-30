"use client";

import Link from "next/link";
import { displayStockName, resolveScorerVersion } from "@/components/screener/auctionTableHelpers";
import {
  HISTORICAL_LEGACY_LABEL, auctionStrategyLabels, isV6MainPoolCandidate, isValidIsoDay,
  leftAuctionShortStrategy, resolveAuctionQuantScore, verifyLeftAuctionRowFromCache,
} from "@/components/screener/auctionPresentation";
import { useAuctionPlan } from "@/components/screener/useAuctionPlan";
import { auctionRefresh, shanghaiDay } from "@/components/screener/auctionPlan";
import { cloneElement, useCallback, useState, type MouseEvent } from "react";
import { AuctionAiBadge } from "@/components/screener/AuctionAiBadge";
import { useAuctionRefresh } from "@/components/screener/useAuctionRefresh";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { auctionAction, AuctionRowDetails } from "./AuctionRowDetails";
import { useQuery, useQueryClient } from "@tanstack/react-query";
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
import { auctionQuote, orderQuotes } from "./watchlistOrder";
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

export function isCnAuctionWindow(): boolean {
  return auctionRefresh(new Date()) !== 60_000;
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

function matrixRow(item: AuctionCandidateItem, liveColumns: boolean, version: "v5" | "v6") {
  const quantScore = resolveAuctionQuantScore(item);
  const projectedLabels = auctionStrategyLabels(item, version);
  const shortStrategy = leftAuctionShortStrategy(item, version);
  return {
    symbol: item.symbol,
    name: displayStockName(item),
    item,
    ...auctionQuote(item, liveColumns),
    strength: Number.isFinite(item.dual_ai_prob) ? item.dual_ai_prob : (quantScore ?? Number.NaN),
    tier: matrixTierBadge(item.verdict_tier),
    amount: item.auc_amt_yi,
    details: [item.sector_name, shortStrategy].filter(Boolean).join(" · "),
    tooltip: (item.m_price > 0 ? `撮合价 ${fmtPrice(item.m_price)} · ` : "") + buildAuctionTooltip({
      aucStrength: quantScore,
      aucSignal: projectedLabels[0],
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
    name: displayStockName(item),
    item: null,
    live: false,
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

export async function getAuctionRows(mode: AuctionMode, broken: BrokenFilter) {
  if (mode === "matrix") {
    const result = await callAuctionApi.getAuctionMatrix({ strategy: "all" });
    const version = resolveScorerVersion(result);
    const isV6 = result.scorer_version === "v6";
    const candidates = result.candidates.slice(0, 30);
    const liveColumns = candidates.some((item) => auctionQuote(item).live);
    return {
      day: result.trade_date,
      stage: result.phase_label,
      scorer_version: result.scorer_version,
      is_historical_replay: Boolean(result.is_historical_replay),
      display_state: result.display_state,
      ai_status: isV6 ? result.ai_status : "historical",
      ai_status_label: isV6 ? result.ai_status_label : HISTORICAL_LEGACY_LABEL,
      rows: candidates.map((item) => matrixRow(item, liveColumns, version)) as AuctionRow[],
    };
  }
  const items =
    mode === "broken_rebound" ? (await api.brokenBoardAuction(broken)).items : await api.auctionScan();
  return {
    day: items[0]?.tradeDate || "", stage: "竞价记录", scorer_version: undefined,
    is_historical_replay: false, display_state: undefined, ai_status: undefined, ai_status_label: undefined,
    rows: items.map(auctionRow) as AuctionRow[],
  };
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
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const [filter, setFilter] = useState<"all" | "planned" | "rising">("all");
  const client = useQueryClient();
  const queryKey = ["market", "auction-list", mode, broken] as const;
  const { data, isPending, isError, isFetching, refetch } = useQuery({
    queryKey,
    queryFn: () => getAuctionRows(mode, broken),
  });
  const today = shanghaiDay();
  const day = isValidIsoDay(data?.day) ? data.day : "";
  const isLegacyMatrix = mode === "matrix" && Boolean(data && data.scorer_version !== "v6");
  const history = Boolean((day && day !== today) || data?.is_historical_replay);
  const canTactical =
    mode === "matrix" && !hidden && !isError && Boolean(data && day === today) &&
    !isLegacyMatrix && !history && data?.display_state !== "corrupted_archive";
  const verifyLeftTactical = useCallback(
    (symbol: string) =>
      mode === "matrix" && !hidden &&
      verifyLeftAuctionRowFromCache(client, ["market", "auction-list", mode, broken], shanghaiDay(), symbol),
    [broken, client, hidden, mode]
  );
  const { book, plans } = useAuctionPlan(day, history || isLegacyMatrix || !day, false);
  const all = data?.rows ?? [];
  const live = all.some((row) => row.live);
  const planned = all.filter((row) => !hidden && plans?.has(row.symbol));
  const rising = all.filter(({ item }) => item && Number.isFinite(item.after_auc_pct) && (item.after_auc_pct ?? 0) > 0);
  const groups = { all, planned, rising };
  const rows = orderQuotes(mode === "matrix" ? groups[filter] : all, order);
  const link = "/screener?mode=auction" + (history ? "&day=" + day : "");
  const refresh = useCallback(() => refetch({ cancelRefetch: false }), [refetch]);
  useAuctionRefresh("", isFetching, refresh);

  return (
    <>
      <div className="flex shrink-0 flex-col gap-1 border-b border-hairline p-1.5">
        <div className="flex flex-wrap items-center justify-between">
          {auctionModes.map(({ id, label }) => (
            <FilterButton key={id} active={mode === id} onClick={() => setMode(id)}>
              {id === "matrix" && <span className="font-mono-num tabular-nums">09:25</span>}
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
          <time className="font-mono-num tabular-nums">{day || "竞价记录待核"}</time>
          <span className="text-optic">核对计划 ↗</span>
        </span>
        <span className="flex flex-wrap items-center justify-between gap-x-1 gap-y-0.5">
          <span className="font-mono-num tabular-nums">{isError ? "更新中断" : data?.stage}</span>
          {mode === "matrix" && (isLegacyMatrix ? (
            <span role="status" data-legacy-readonly="true" className="rounded bg-purpleWarn/15 px-1.5 py-0.5 text-[10px] font-medium text-purpleWarn">
              {HISTORICAL_LEGACY_LABEL}
            </span>
          ) : (
            <AuctionAiBadge compact status={data?.ai_status} label={data?.ai_status_label} />
          ))}
        </span>
        {book && book.items.length > 0 && (
          <span className="font-mono-num tabular-nums">
            盘前 {book.items.length} 项 · 已核价 {book.checked} 项
          </span>
        )}
      </Link>
      {mode === "matrix" && (
        <div role="group" aria-label="精选筛选" className="mx-1.5 flex h-7 shrink-0 items-center gap-0.5 rounded-full bg-subtle p-0.5 text-[11px]">
          {([["all", "全部"], ["planned", "计划内"], ["rising", "开盘走强"]] as const).map(([id, label]) => (
            <button key={id} type="button" aria-pressed={filter === id} onClick={() => setFilter(id)}
              className="h-6 flex-auto whitespace-nowrap rounded-full px-1 text-ink2 hover:text-ink1 aria-pressed:bg-panel aria-pressed:text-optic">
              {label}{id !== "all" && <span className="ml-1 font-mono-num tabular-nums">{groups[id].length}</span>}
            </button>
          ))}
        </div>
      )}
      <QuoteHeader auction={!live} order={order} onOrder={onOrder} leading={[["strength", "评分"]]} />
      <QuoteScroll key={mode + broken + filter} order={order}>
        {!rows.length && (
          <ListMessage
            title={mode === "broken_rebound" ? "暂无符合条件的断板股" : "暂无符合条件的竞价股"}
            error={isError}
            pending={isPending}
            retry={() => void refetch()}
          >
            {mode === "matrix" && filter === "rising" ? (
              <p className="font-mono-num tabular-nums">{live ? "还没有股票高于竞价撮合价" : "09:30 开盘后按相对竞价涨幅自动筛选"}</p>
            ) : mode === "matrix" && filter === "planned" ? (
              <p>暂无计划内候选，切到「全部」查看其余股票。</p>
            ) : mode === "broken_rebound" && broken === "selected" ? (
              <p>切到「全部红开」查看昨日断板、今日高开的股票。</p>
            ) : (
              <p>
                交易时段自动刷新。
                <br />
                尚无入选股票时，也可查看盘前计划。
              </p>
            )}
          </ListMessage>
        )}
        {rows.map((row) => {
          const rawAction = row.item && canTactical && isV6MainPoolCandidate(row.item) ? auctionAction(row.item) : null;
          const guardedAction = rawAction
            ? cloneElement(rawAction, {
                onClick: (event: MouseEvent<HTMLButtonElement>) => {
                  if (!verifyLeftTactical(row.symbol)) { event.stopPropagation(); event.preventDefault(); return; }
                  rawAction.props.onClick?.(event);
                },
              })
            : null;
          return (
          <QuoteRow
            key={row.symbol}
            symbol={row.symbol}
            name={row.name}
            price={row.price}
            change={row.change}
            onSelect={onSelect}
            title={`${row.name}  ${row.details}\n${row.tooltip}`}
            action={guardedAction}
            badge={
              row.strength != null &&
              Number.isFinite(row.strength) && (
                <span
                  className={`font-mono-num tabular-nums shrink-0 rounded px-1 text-[10px] leading-4 ${aucStrengthBadgeCls(row.strength)}`}
                >
                  {Math.round(row.strength)}
                  <span className={styles.scoreUnit}>分</span>
                </span>
              )
            }
          >
            {row.item ? (
              <AuctionRowDetails item={row.item} planned={!hidden && Boolean(plans?.has(row.symbol))}
                tier={row.tier} details={row.details} showMatch={live && !row.live} />
            ) : (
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
            )}
            {!row.item && row.amount > 0 && Number.isFinite(row.amount) && (
              <span className="font-mono-num tabular-nums shrink-0">{fmtPrice(row.amount)}亿</span>
            )}
          </QuoteRow>
          );
        })}
      </QuoteScroll>
    </>
  );
}
