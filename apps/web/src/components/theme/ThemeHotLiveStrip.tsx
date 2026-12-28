"use client";

import { useEffect, useReducer } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, EyeOff, Flame, History } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import {
  fetchThemeHotLive,
  themeHotLiveQueryKey,
  type ThemeHotLiveResponse,
} from "@/lib/liveEnrichmentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { tone } from "./themeDiscovery";

interface Props {
  day?: string | null;
  onSelectTheme: (themeName: string) => void;
  onOpenStock?: (symbol: string) => void;
}

const SHANGHAI_OFFSET = 8 * 3600_000;
const DAY_MS = 24 * 3600_000;

// The query retains its last successful timestamp across unsuccessful refetches.
function useBoardClock(enabled: boolean, receivedAt: number, sourceAge: number) {
  const [tick, advance] = useReducer((n: number) => n + 1, 0);
  const expiresAt = receivedAt + (1800 - sourceAge) * 1000;
  useEffect(() => {
    if (!enabled) return;
    const now = Date.now();
    const midnight = DAY_MS - ((now + SHANGHAI_OFFSET) % DAY_MS);
    const delay = expiresAt >= now ? Math.min(midnight, expiresAt - now + 1) : midnight;
    const timer = window.setTimeout(advance, delay);
    const onVisibility = () => {
      if (!document.hidden) advance();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [enabled, expiresAt, tick]);
  const now = Date.now();
  return { today: new Date(now + SHANGHAI_OFFSET).toISOString().slice(0, 10), expired: now > expiresAt };
}

export function ThemeHotLiveStrip({ day, onSelectTheme, onOpenStock }: Props) {
  const queryClient = useQueryClient();
  const privacyBlocked = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const accessToken = useAuthStore((s) => (privacyBlocked ? null : s.accessToken));
  const authUser = useAuthStore((s) => (privacyBlocked ? null : s.authUser));
  const owner = authUser?.user_id ?? null;
  const isHistorical = Boolean(day?.trim());
  const isLoggedIn = Boolean(accessToken || authUser);
  const canFetch = !isHistorical && !privacyBlocked && isLoggedIn;

  useEffect(() => {
    if (privacyBlocked) {
      void queryClient.cancelQueries({ queryKey: ["market", "themes-hot-live"] });
    }
  }, [privacyBlocked, queryClient]);

  const query = useQuery<ThemeHotLiveResponse, Error>({
    queryKey: themeHotLiveQueryKey(day, owner),
    queryFn: ({ signal }) =>
      fetchThemeHotLive({
        token: accessToken,
        asOf: day,
        limit: 16,
        signal,
      }),
    enabled: canFetch,
    staleTime: 60_000,
    refetchInterval: canFetch ? 90_000 : false,
    refetchIntervalInBackground: false,
    retry: false,
    refetchOnWindowFocus: false,
  });

  const data = query.data;
  const { today, expired } = useBoardClock(canFetch && !!data, query.dataUpdatedAt, data?.age_seconds ?? 0);
  if (privacyBlocked) {
    return (
      <div
        data-testid="theme-hot-live-privacy"
        className="flex h-7 min-w-0 shrink-0 items-center gap-1.5 border-b border-hairline bg-rail/40 px-2.5 text-[11px] text-ink2"
      >
        <EyeOff className="h-3 w-3 shrink-0 text-gold" />
        <span className="truncate">盘中热榜 · 隐私遮挡模式已开启，已隐藏热门题材与领涨股</span>
      </div>
    );
  }

  if (isHistorical) {
    return (
      <div
        data-testid="theme-hot-live-historical"
        className="flex h-7 min-w-0 shrink-0 items-center gap-1.5 border-b border-hairline bg-rail/40 px-2.5 text-[11px] text-ink2"
      >
        <History className="h-3 w-3 shrink-0 text-gold" />
        <span className="truncate">盘中实时热门题材榜 · 仅实时盘中可用（历史回看模式已隐藏）</span>
      </div>
    );
  }

  if (!isLoggedIn) {
    return null;
  }

  const items = data?.items ?? [];
  const boardDate = data?.data_date;
  const collected = data?.updated_at?.slice(5, 16).replace("T", " ");
  const mixed = items.some((it) => it.board_date && it.board_date !== boardDate);
  const stale = !!data && (data.is_stale || expired || query.isError ||
    (boardDate && boardDate < today) || items.some((it) => it.board_date && it.board_date < today));

  return (
    <div
      data-testid="theme-hot-live-strip"
      className="flex min-w-0 shrink-0 flex-wrap items-center gap-x-1.5 gap-y-1 border-b border-hairline bg-rail/50 px-2.5 py-1 text-xs sm:h-8 sm:flex-nowrap"
    >
      <span className="inline-flex shrink-0 items-center gap-1 text-[11px] font-semibold text-up">
        <Flame className="h-3.5 w-3.5" />
        盘中热榜
      </span>
      {data?.status === "ok" && (
        <span data-testid="theme-hot-live-date" className="font-mono-num shrink-0 text-[10px] text-ink2">
          {boardDate ? `榜单 ${boardDate}` : mixed ? "分日榜单" : "榜单日未知"}
          {collected && <span className="ml-1.5">采集 {collected}</span>}
        </span>
      )}
      {stale && (
        <span
          data-testid="theme-hot-live-stale"
          className="inline-flex shrink-0 items-center gap-0.5 rounded border border-gold/50 bg-gold/15 px-1 py-0 text-[10px] font-semibold text-gold"
        >
          <AlertCircle className="h-2.5 w-2.5" />
          {query.isError ? "刷新失败 · 已延迟" : "已延迟"}
        </span>
      )}

      {query.isPending && items.length === 0 ? (
        <span className="text-[11px] text-ink2">加载实时热门题材…</span>
      ) : data?.status === "ok" && items.length > 0 ? (
        <div className="flex min-w-0 basis-full items-center gap-1.5 overflow-x-auto sm:flex-1 [scrollbar-width:none]">
          {items.slice(0, 12).map((item) => (
            <div
              key={`${item.board_date}-${item.rank}-${item.theme_symbol}`}
              className="inline-flex shrink-0 items-center gap-1 rounded border border-hairline/80 bg-panel px-1.5 py-0.5 text-[11px]"
            >
              <button
                type="button"
                onClick={() => onSelectTheme(item.theme_name)}
                className="inline-flex items-center gap-1 text-ink1 hover:text-optic"
              >
                <span className="font-mono-num text-[10px] font-bold text-gold">#{item.rank}</span>
                <span className="max-w-[96px] truncate font-medium">{item.theme_name}</span>
                {mixed && <span className="font-mono-num text-[10px] text-ink2">{item.board_date?.slice(5) || "榜单日未知"}</span>}
                {typeof item.pct_chg === "number" && Number.isFinite(item.pct_chg) && (
                  <span className={`font-mono-num font-semibold ${tone(item.pct_chg)}`}>
                    {fmtPct(item.pct_chg)}
                  </span>
                )}
              </button>
              {!stale && !boardDate && !item.board_date && item.lead_stock_name && (
                <span className="text-[10px] text-ink2">{item.lead_stock_name}</span>
              )}
              {!stale && (boardDate || item.board_date) && item.lead_stock_name && item.lead_stock_symbol && onOpenStock && (
                <button
                  type="button"
                  onClick={() => onOpenStock(item.lead_stock_symbol!)}
                  title={`查看领涨股 ${item.lead_stock_name}`}
                  className="border-l border-hairline/70 pl-1 text-[10px] text-ink2 hover:text-optic"
                >
                  {item.lead_stock_name}
                </button>
              )}
            </div>
          ))}
        </div>
      ) : (
        <span className="truncate text-[11px] text-ink2">
          {data?.note || "暂无盘中实时热门题材数据"}
        </span>
      )}
    </div>
  );
}
