"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowUp, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPrice, safeDiv } from "@/lib/formatters";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import {
  BoardLabel,
  FilterButton,
  ListMessage,
  QuoteHeader,
  QuoteRow,
  QuoteScroll,
  type QuoteListProps,
} from "./QuoteList";
import { orderQuotes } from "./watchlistOrder";

export function StrongList({ onSelect, order, onOrder }: QuoteListProps) {
  const query = useQuery({
    queryKey: ["market", "limit-radar"],
    queryFn: api.limitRadar,
  });
  const rows = orderQuotes((query.data ?? []).map((item) => ({
    item,
    price: item.price != null && Number.isFinite(item.price) && item.price > 0 ? item.price : null,
    change: item.pctChg,
    boards: item.boards,
    seal: Number.isFinite(item.sealAmtYi) && item.sealAmtYi > 0 ? item.sealAmtYi : null,
  })), order);
  const sealOnly = rows.length > 0 && !rows.some((row) => row.price !== null);
  const maxSeal = rows.reduce((largest, { seal }) => Math.max(largest, seal ?? 0), 0);

  return (
    <>
      <QuoteHeader trends
        order={order}
        onOrder={onOrder}
        sealOnly={sealOnly}
        leading={sealOnly ? [["boards", "连板"]] : [["boards", "连板"], ["seal", "封单"]]}
      />
      <QuoteScroll symbols={rows.map(row => row.item.symbol)} order={order}>
        {!rows.length && (
          <ListMessage
            title="暂时没有强势股"
            pending={query.isPending}
            error={query.isError}
            retry={() => void query.refetch()}
          />
        )}
        {rows.map(({ item, seal, price, change }) => {
          const code = item.symbol.split(".")[0];
          const sealTime = item.sealTime && item.sealTime !== "—" ? item.sealTime : "";
          const amount = seal ? `${fmtPrice(seal)}亿` : "—";
          const label = [item.name, code, item.tag, sealTime, seal && `封单额 ${amount}`].filter(Boolean).join("  ");
          return (
            <QuoteRow
              key={item.symbol}
              symbol={item.symbol}
              name={item.name}
              price={price}
              amountLabel={sealOnly ? amount : undefined}
              change={change}
              onSelect={onSelect}
              title={label}
              badge={item.boards > 0 ? <BoardLabel boards={item.boards} /> : <span className="text-[11px] text-ink2">趋势</span>}
            >
              <span className="font-mono-num mr-0.5 border-r border-line-strong pr-2 leading-3">{code}</span>
              <span className="truncate">
                {sealTime ? (
                  <>
                    <span className="font-mono-num">{sealTime}</span>
                    {["封板", "早盘封死"].includes(item.tag) ? "封板" : item.tag === "换手回封" ? "回封" : item.tag}
                  </>
                ) : item.tag}
              </span>
              {seal ? (
                <span aria-hidden className="mx-0.5 h-[3px] flex-1 overflow-hidden rounded-full bg-ink2/15">
                  <span
                    className="block h-full rounded-full bg-optic/65"
                    style={{ width: `${safeDiv(seal, maxSeal) * 100}%` }}
                  />
                </span>
              ) : <span className="flex-1" />}
              {!sealOnly && <span className="font-mono-num text-right" aria-label={`封单额 ${amount}`}>{amount}</span>}
            </QuoteRow>
          );
        })}
      </QuoteScroll>

      {rows.length > 0 && (
        <div className="flex shrink-0 items-center justify-between border-t border-hairline px-3 py-1 text-[11px] text-ink2">
          <span>共 <b className="font-mono-num font-medium text-ink1">{rows.length}</b> 只</span>
          <span className="inline-flex items-center gap-1.5" title="横条长度表示封单额与榜内最高封单额的比例">
            <span className="h-[3px] w-4 rounded-full bg-optic/65" />
            {query.isError ? "刷新失败，显示上次行情" : "封单额 " + (rows[0].item.tradeDate?.slice(5) ?? "")}
          </span>
          <button
            type="button"
            title="刷新强势股"
            disabled={query.isFetching}
            onClick={() => void query.refetch()}
            className="rounded-md p-1.5 hover:bg-subtle hover:text-ink1"
          >
            <RefreshCw size={13} className={query.isFetching ? "animate-spin" : ""} />
          </button>
        </div>
      )}
    </>
  );
}

const signalTone = {
  warn: "text-purpleWarn",
  up: "text-up",
  gold: "text-gold",
  neutral: "text-ink2",
};

export function HotList({
  source, setSource, order, onOrder, onSelect,
}: QuoteListProps & { source: string; setSource: (source: string) => void }) {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const [refreshing, setRefreshing] = useState(false);
  const query = useQuery({
    queryKey: ["intel", "hot-ranks", source, 30],
    queryFn: () => api.intelHotRanks(source, 30),
  });
  const rows = orderQuotes((query.data?.items ?? []).map((item) => ({
    item, price: item.price, change: item.pct_chg, rank: item.rank_num,
  })), order);

  async function refresh() {
    if (refreshing || query.isFetching) return;
    setRefreshing(true);
    try {
      const { accessToken, authUser } = useAuthStore.getState();
      if (authUser?.role === "admin" && accessToken) await api.intelRefresh("intraday", accessToken);
      await query.refetch({ throwOnError: true });
      pushToast({ title: "人气榜已刷新", tone: "success" });
    } catch {
      pushToast({ title: "人气榜刷新失败，请稍后重试", tone: "warn" });
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <>
      <div className="flex shrink-0 items-center justify-between border-b border-hairline px-2 py-1.5">
        <div className="flex flex-wrap gap-0.5">
          <FilterButton active={source === "ALL"} onClick={() => setSource("ALL")}>综合</FilterButton>
          {(query.data?.available_sources ?? []).map((src) => (
            <FilterButton key={src.id} active={source === src.id} onClick={() => setSource(src.id)}>
              {src.label.replace("人气榜", "").replace("人气", "") || src.label}
            </FilterButton>
          ))}
        </div>
        <button
          type="button"
          title="刷新人气榜"
          disabled={refreshing || query.isFetching}
          onClick={() => void refresh()}
          className="shrink-0 rounded-md p-2 text-ink2 hover:bg-subtle hover:text-ink1"
        >
          <RefreshCw size={14} className={refreshing || query.isFetching ? "animate-spin text-optic" : ""} />
        </button>
      </div>
      <QuoteHeader order={order} onOrder={onOrder} leading={[["rank", "人气排名"]]} />
      <QuoteScroll key={source} order={order}>
        {!rows.length && (
          <ListMessage
            title="暂无上榜个股"
            pending={query.isPending}
            error={query.isError}
            retry={() => void query.refetch()}
          />
        )}
        {rows.map(({ item, price, change }) => (
          <QuoteRow
            key={`${item.symbol}-${item.rank_num}`}
            symbol={item.symbol}
            name={item.name}
            price={price}
            change={change}
            onSelect={onSelect}
            prefix={
              <span
                className={`font-mono-num w-4 shrink-0 text-center text-xs font-semibold ${item.rank_num <= 3 ? "text-gold" : "text-ink2"}`}
                title={item.origin_rank ? `单榜原位 ${item.origin_rank}` : undefined}
              >
                {item.rank_num}
              </span>
            }
            badge={<BoardLabel boards={item.boards} />}
          >
            {item.rank_change > 0 && (
              <span className="font-mono-num inline-flex items-center text-up"><ArrowUp size={11} />{item.rank_change}</span>
            )}
            <span className={`shrink-0 ${signalTone[item.signal_tone]}`}>{item.signal_label}</span>
            <span className="truncate" title={item.lhb_profile}>{item.lhb_profile}</span>
            <span className="ml-auto shrink-0">{item.sources[0] || "综合"}</span>
          </QuoteRow>
        ))}
      </QuoteScroll>
    </>
  );
}
