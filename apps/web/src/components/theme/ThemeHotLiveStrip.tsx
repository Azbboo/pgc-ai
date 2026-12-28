"use client";

import { useQuery } from "@tanstack/react-query";
import { Flame, History } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import {
  fetchThemeHotLive,
  themeHotLiveQueryKey,
  type ThemeHotLiveResponse,
} from "@/lib/liveEnrichmentApi";
import { useAuthStore } from "@/stores/useTerminalStore";
import { tone } from "./themeDiscovery";

interface Props {
  day?: string | null;
  onSelectTheme: (themeName: string) => void;
  onOpenStock?: (symbol: string) => void;
}

export function ThemeHotLiveStrip({ day, onSelectTheme, onOpenStock }: Props) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const owner = authUser?.user_id ?? null;
  const isHistorical = Boolean(day?.trim());
  const isLoggedIn = Boolean(accessToken || authUser);

  const query = useQuery<ThemeHotLiveResponse, Error>({
    queryKey: themeHotLiveQueryKey(day, owner),
    queryFn: ({ signal }) =>
      fetchThemeHotLive({
        token: accessToken,
        asOf: day,
        limit: 16,
        signal,
      }),
    enabled: !isHistorical && isLoggedIn,
    staleTime: 60_000,
    retry: false,
    refetchOnWindowFocus: false,
  });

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

  const data = query.data;
  const items = data?.items ?? [];

  return (
    <div
      data-testid="theme-hot-live-strip"
      className="flex h-8 min-w-0 shrink-0 items-center gap-1.5 border-b border-hairline bg-rail/50 px-2.5 text-xs"
    >
      <span className="inline-flex shrink-0 items-center gap-1 text-[11px] font-semibold text-up">
        <Flame className="h-3.5 w-3.5" />
        盘中热榜
      </span>

      {query.isPending && items.length === 0 ? (
        <span className="text-[11px] text-ink2">加载实时热门题材…</span>
      ) : data?.status === "ok" && items.length > 0 ? (
        <div className="flex h-full min-w-0 flex-1 items-center gap-1.5 overflow-x-auto [scrollbar-width:none]">
          {items.slice(0, 12).map((item) => (
            <div
              key={`${item.rank}-${item.theme_symbol}`}
              className="inline-flex shrink-0 items-center gap-1 rounded border border-hairline/80 bg-panel px-1.5 py-0.5 text-[11px]"
            >
              <button
                type="button"
                onClick={() => onSelectTheme(item.theme_name)}
                className="inline-flex items-center gap-1 text-ink1 hover:text-optic"
              >
                <span className="font-mono-num text-[10px] font-bold text-gold">#{item.rank}</span>
                <span className="max-w-[96px] truncate font-medium">{item.theme_name}</span>
                {typeof item.pct_chg === "number" && Number.isFinite(item.pct_chg) && (
                  <span className={`font-mono-num font-semibold ${tone(item.pct_chg)}`}>
                    {fmtPct(item.pct_chg)}
                  </span>
                )}
              </button>
              {item.lead_stock_name && item.lead_stock_symbol && onOpenStock && (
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
