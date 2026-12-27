"use client";

import { useEffect, useMemo, useState } from "react";
import { Flame, Search, Users, X } from "lucide-react";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { api } from "@/lib/api";
import { isReadOnlySession } from "@/lib/authSession";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { KolReviewItem } from "@/types/terminal";
import { MiniStanceBar } from "./MiniStanceBar";
import {
  filterAndSortStockGroups,
  formatShortReviewTime,
  groupReviewsByStock,
  type KolFeedSortMode,
  type KolFeedStanceFilter,
} from "./kolFeedHelpers";
import { KolRecentStockDetail } from "./KolRecentStockDetail";
import { KolWorkbar, type KolNav } from "./KolWorkbar";

const STANCE_FILTERS: Array<{ id: KolFeedStanceFilter; label: string }> = [
  { id: "ALL", label: "全部" },
  { id: "BULL", label: "看多" },
  { id: "PULLBACK", label: "低吸" },
  { id: "DIVERGE", label: "分歧" },
  { id: "BEAR", label: "避险" },
];

export function KolRecentFeedList({
  subMode = "recent",
  onChangeSub,
  reviews,
  loading,
  error = false,
  onRetry,
  onSelectStock,
  onInspectStock,
  onInspectAuthor,
  onAskStock,
}: Partial<KolNav> & {
  reviews: KolReviewItem[];
  loading: boolean;
  error?: boolean;
  onRetry?: () => void;
  onSelectStock: (symbol: string) => void;
  onInspectStock?: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onInspectAuthor?: (authorId: string) => void;
  onAskStock?: (symbol: string, stockName: string, review: string) => void;
}) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const inspectStock = onInspectStock ?? openQuickView;
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [stance, setStance] = useState<KolFeedStanceFilter>("ALL");
  const [sortBy, setSortBy] = useState<KolFeedSortMode>("latest");
  const [search, setSearch] = useState("");
  const [selectedSymbol, setSelectedSymbol] = useState<string>("");
  const [addingSymbol, setAddingSymbol] = useState<string | null>(null);

  const watchSet = useMemo(
    () => new Set(watchlistItems.map((w) => w.symbol.toUpperCase())),
    [watchlistItems]
  );

  const allGroups = useMemo(() => groupReviewsByStock(reviews), [reviews]);

  const visibleGroups = useMemo(
    () => filterAndSortStockGroups(allGroups, { stance, sortBy, search }),
    [allGroups, stance, sortBy, search]
  );

  useEffect(() => {
    if (visibleGroups.length === 0) {
      if (selectedSymbol) setSelectedSymbol("");
      return;
    }
    if (!visibleGroups.some((g) => g.symbol === selectedSymbol)) {
      setSelectedSymbol(visibleGroups[0].symbol);
    }
  }, [visibleGroups, selectedSymbol]);

  const activeGroup = useMemo(
    () => visibleGroups.find((g) => g.symbol === selectedSymbol) ?? visibleGroups[0] ?? null,
    [visibleGroups, selectedSymbol]
  );

  const totalHumanReviews = useMemo(
    () => visibleGroups.reduce((acc, g) => acc + g.reviews.length, 0),
    [visibleGroups]
  );

  const feedStockQueue = useMemo<QuickViewQueueContext>(
    () => ({
      title: "最新实盘热议个股",
      items: visibleGroups.map((g) => ({
        symbol: g.symbol,
        name: g.stockName,
        tag: `${g.uniqueAuthors.length}人谈`,
      })),
    }),
    [visibleGroups]
  );

  const handleAddWatchlist = async (symbol: string, stockName: string) => {
    if (isReadOnlySession(authUser, accessToken) || !accessToken) {
      useTerminalStore.getState().openGuestAuthGate("登录后可将点评标的加入自选股");
      return;
    }
    if (watchSet.has(symbol.toUpperCase())) {
      pushToast({ title: `${stockName} 已在自选列表中`, tone: "info" });
      return;
    }
    setAddingSymbol(symbol);
    try {
      const res = await api.addWatchlist(accessToken, symbol);
      setWatchlist(res.groups, res.items);
      pushToast({ title: `已将 ${stockName} 加入自选`, tone: "success" });
    } catch {
      pushToast({ title: "加入自选失败，请稍后重试", tone: "danger" });
    } finally {
      setAddingSymbol(null);
    }
  };

  const stanceTabs = (
    <div className="flex items-center gap-0.5 rounded-subtle border border-hairline bg-subtle p-0.5 text-[11px]">
      {STANCE_FILTERS.map((f) => (
        <button
          key={f.id}
          type="button"
          onClick={() => setStance(f.id)}
          className={`rounded-subtle px-2 py-0.5 font-semibold transition-colors ${
            stance === f.id ? "bg-panel text-optic" : "text-ink2 hover:text-ink1"
          }`}
        >
          {f.label}
        </button>
      ))}
    </div>
  );

  const searchInput = (
    <div className="relative w-full lg:w-44">
      <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-ink2" />
      <input
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="搜股票 / 代码 / 选手"
        className="h-6 w-full rounded-subtle border border-hairline bg-subtle pl-7 pr-6 text-[11px] text-ink1 outline-none focus:border-optic"
      />
      {search && (
        <button
          type="button"
          onClick={() => setSearch("")}
          aria-label="清空搜索"
          className="absolute right-1.5 top-1 text-ink2 hover:text-ink1"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );

  const activeFilterCount = (stance !== "ALL" ? 1 : 0) + (sortBy !== "latest" ? 1 : 0) + (search.trim() ? 1 : 0);

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      {onChangeSub && (
        <KolWorkbar
          subMode={subMode}
          onChangeSub={onChangeSub}
          activeFilterCount={activeFilterCount}
          desktopControls={
            <>
              <div className="flex items-center gap-1.5">
                {stanceTabs}
                <PrecisionSelect<KolFeedSortMode>
                  aria-label="实盘点评排序"
                  value={sortBy}
                  onChange={setSortBy}
                  options={[
                    ["latest", "按最新点评"],
                    ["most_discussed", "按最多人谈"],
                    ["bull_consensus", "按看多共识"],
                  ]}
                />
              </div>
              <div className="flex items-center gap-2">
                <span className="font-mono-num hidden text-[11px] text-ink2 xl:inline">
                  共 {visibleGroups.length} 股 · {totalHumanReviews} 条点评
                </span>
                {searchInput}
              </div>
            </>
          }
          mobileFilterPanel={
            <div className="space-y-2.5 text-[11px]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-ink2">立场</span>
                {stanceTabs}
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-ink2">排序</span>
                <PrecisionSelect<KolFeedSortMode>
                  aria-label="实盘点评排序"
                  value={sortBy}
                  onChange={setSortBy}
                  options={[
                    ["latest", "按最新点评"],
                    ["most_discussed", "按最多人谈"],
                    ["bull_consensus", "按看多共识"],
                  ]}
                />
              </div>
              {searchInput}
            </div>
          }
        />
      )}

      {error ? (
        <div role="status" className="m-2.5 panel-card flex flex-col items-center gap-2 py-12 text-center text-xs text-ink2">
          <p>实盘点评读取失败，请刷新重试。</p>
          {onRetry && (
            <button type="button" onClick={onRetry} className="desk-button">
              重试加载
            </button>
          )}
        </div>
      ) : loading ? (
        <div className="m-2.5 panel-card py-12 text-center text-xs text-ink2">
          正在按股票聚合最新真人实盘点评...
        </div>
      ) : allGroups.length === 0 ? (
        <div className="m-2.5 panel-card py-12 text-center text-xs text-ink2">
          暂未收录真人公开个股点评，请稍后刷新。
        </div>
      ) : visibleGroups.length === 0 ? (
        <div className="m-2.5 panel-card py-12 text-center text-xs text-ink2">
          暂无符合筛选条件的个股点评
        </div>
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-2.5 overflow-hidden p-2.5 lg:grid-cols-12">
          {/* Left 5 Cols: Grouped Stock List */}
          <section className="panel-card flex min-h-0 flex-col gap-2 p-3 lg:col-span-5">
            <div className="flex shrink-0 items-center justify-between border-b border-hairline pb-2">
              <span className="font-bold text-ink1">按股归并清单</span>
              <span className="text-[11px] text-ink2">点选左侧查看同股全部观点</span>
            </div>

            <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1 max-lg:max-h-[40dvh]">
              {visibleGroups.map((g) => {
                const active = activeGroup?.symbol === g.symbol;
                return (
                  <button
                    key={g.symbol}
                    type="button"
                    onClick={() => setSelectedSymbol(g.symbol)}
                    className={`w-full rounded-subtle border p-3 text-left transition-colors ${
                      active
                        ? "border-optic/70 bg-optic/10 shadow-sm"
                        : "border-hairline bg-subtle/40 hover:border-optic/40 hover:bg-subtle/80"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-1.5">
                        <span className="truncate text-[13px] font-bold text-ink1">
                          {g.stockName}
                        </span>
                        <span className="font-mono-num shrink-0 text-[11px] text-ink2">
                          {g.symbol.split(".")[0]}
                        </span>
                        {g.hasHotRankBadge && (
                          <span className="inline-flex shrink-0 items-center gap-0.5 rounded-subtle border border-up/40 bg-up/10 px-1.5 py-0.5 text-[11px] font-semibold text-up">
                            <Flame className="h-2.5 w-2.5" />
                            人气上榜
                          </span>
                        )}
                      </div>
                      <span className="font-mono-num shrink-0 text-[11px] text-ink2">
                        {formatShortReviewTime(g.latestPublishedAt, "")}
                      </span>
                    </div>

                    <div className="mt-2">
                      <MiniStanceBar counts={g.stanceCounts} />
                    </div>

                    <div className="mt-2 flex items-center justify-between gap-2 border-t border-hairline/60 pt-1.5 text-[11px] text-ink2">
                      <span className="inline-flex items-center gap-1 font-medium text-ink1">
                        <Users className="h-3 w-3 text-optic" />
                        {g.uniqueAuthors.length} 位选手 · {g.reviews.length} 条
                      </span>
                      <span className="truncate">
                        {g.uniqueAuthors.slice(0, 3).join("、")}
                        {g.uniqueAuthors.length > 3 ? " 等" : ""}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </section>

          <KolRecentStockDetail
            activeGroup={activeGroup}
            feedStockQueue={feedStockQueue}
            inWatch={Boolean(activeGroup && watchSet.has(activeGroup.symbol))}
            adding={Boolean(activeGroup && addingSymbol === activeGroup.symbol)}
            onInspectStock={inspectStock}
            onSelectStock={onSelectStock}
            onInspectAuthor={onInspectAuthor}
            onAddWatchlist={(sym, name) => void handleAddWatchlist(sym, name)}
            onAskStock={onAskStock}
          />
        </div>
      )}
    </div>
  );
}
