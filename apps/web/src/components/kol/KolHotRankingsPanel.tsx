"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { Flame, Search, ShieldAlert, TrendingUp, X } from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { isReadOnlySession } from "@/lib/authSession";
import { updateStockList, useTodayPlanSymbols } from "@/lib/stockLists";
import { kolRankingsQuery } from "@/lib/workspaceQueries";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { KolHotDirectionItem, KolHotStockItem } from "@/types/terminal";
import { KolDirectionRankings } from "./KolDirectionRankings";
import { KolHotStockCard } from "./KolHotStockCard";
import { KolWorkbar, type KolNav } from "./KolWorkbar";

interface KolHotRankingsPanelProps extends Partial<KolNav> {
  onInspectAuthor: (authorId: string) => void;
  onInspectStock?: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onAskStock?: (symbol: string, name: string, review: string) => void;
}

export function KolHotRankingsPanel({
  subMode = "rankings",
  onChangeSub,
  onInspectAuthor,
  onInspectStock,
  onAskStock,
}: KolHotRankingsPanelProps) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const inspectStock = onInspectStock ?? openQuickView;
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const hiddenPlan = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const planSet = useTodayPlanSymbols(!hiddenPlan);

  const [days, setDays] = useState<1 | 3 | 7>(3);
  const [hideHighRisk, setHideHighRisk] = useState(false);
  const [search, setSearch] = useState("");
  const [selectedDirection, setSelectedDirection] = useState<string | null>(null);
  const [expandedSymbol, setExpandedSymbol] = useState<string | null>(null);
  const [addingSymbol, setAddingSymbol] = useState<string | null>(null);
  const [mobilePane, setMobilePane] = useState<"directions" | "stocks">("directions");

  const owner = useAuthStore((s) => (s.accessToken ? s.authUser?.user_id ?? null : null));
  const { data: payload, isLoading: loading, isError } = useQuery(
    kolRankingsQuery(owner, accessToken, days, hideHighRisk)
  );

  const watchSet = useMemo(
    () => new Set(watchlistItems.map((w) => w.symbol.toUpperCase())),
    [watchlistItems]
  );

  const filteredDirections = useMemo<KolHotDirectionItem[]>(() => {
    const rows = payload?.directions ?? [];
    const q = search.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter(
      (d) =>
        d.direction_name.toLowerCase().includes(q) ||
        d.leading_stocks.some(
          (ls) =>
            ls.stock_name.toLowerCase().includes(q) || ls.symbol.toLowerCase().includes(q)
        )
    );
  }, [payload, search]);

  const filteredStocks = useMemo<KolHotStockItem[]>(() => {
    const rows = payload?.stocks ?? [];
    const q = search.trim().toLowerCase();
    return rows.filter((st) => {
      if (selectedDirection && !st.directions.includes(selectedDirection)) return false;
      if (!q) return true;
      return (
        st.stock_name.toLowerCase().includes(q) ||
        st.symbol.toLowerCase().includes(q) ||
        st.primary_direction.toLowerCase().includes(q) ||
        st.top_authors.some((a) => a.author_name.toLowerCase().includes(q))
      );
    });
  }, [payload, selectedDirection, search]);

  const stocksQueue = useMemo<QuickViewQueueContext>(
    () => ({
      title: selectedDirection ? `${selectedDirection} · 热议个股` : "热议个股共识榜",
      items: filteredStocks.map((st) => ({
        symbol: st.symbol,
        name: st.stock_name,
        tag: st.primary_direction || undefined,
      })),
    }),
    [filteredStocks, selectedDirection]
  );

  const handleAddWatchlist = async (symbol: string, stockName: string) => {
    if (isReadOnlySession(authUser, accessToken) || !accessToken) {
      useTerminalStore.getState().openGuestAuthGate("登录后可将热门标的加入自选股");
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

  const handleAddPlan = (symbol: string, stockName: string) => {
    void updateStockList("plan", symbol, stockName, queryClient, false, "选手热议");
  };

  const handleSelectDirection = (updater: React.SetStateAction<string | null>) => {
    setSelectedDirection((prev) => {
      const next = typeof updater === "function" ? updater(prev) : updater;
      if (next) setMobilePane("stocks");
      return next;
    });
  };

  const activeFilterCount =
    (days !== 3 ? 1 : 0) + (hideHighRisk ? 1 : 0) + (search.trim() ? 1 : 0);

  const windowControls = (
    <div className="flex items-center gap-0.5 rounded-subtle border border-hairline bg-subtle p-0.5 text-[11px]">
      {([1, 3, 7] as const).map((w) => (
        <button
          key={w}
          type="button"
          aria-pressed={days === w}
          onClick={() => setDays(w)}
          className={`font-mono-num rounded-subtle px-2 py-0.5 font-semibold ${
            days === w ? "bg-panel text-optic" : "text-ink2 hover:text-ink1"
          }`}
        >
          {w === 1 ? "今日" : `近${w}日`}
        </button>
      ))}
    </div>
  );

  const highRiskButton = (
    <button
      type="button"
      aria-pressed={hideHighRisk}
      onClick={() => setHideHighRisk((v) => !v)}
      className={`inline-flex items-center gap-1 rounded-subtle border px-2 py-0.5 text-[11px] font-semibold ${
        hideHighRisk
          ? "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn"
          : "border-hairline bg-subtle text-ink2 hover:text-ink1"
      }`}
    >
      <ShieldAlert className="h-3 w-3" />
      {hideHighRisk ? "已过滤高危吹票" : "过滤高危吹票"}
    </button>
  );

  const searchBox = (
    <div className="relative w-full lg:w-44">
      <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-ink2" />
      <input
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="搜方向 / 代码 / 选手"
        aria-label="搜方向 / 代码 / 选手"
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
                {windowControls}
                {highRiskButton}
                {selectedDirection && (
                  <button
                    type="button"
                    onClick={() => setSelectedDirection(null)}
                    className="inline-flex items-center gap-1 rounded-subtle border border-optic/50 bg-optic/15 px-2 py-0.5 text-[11px] font-semibold text-optic"
                  >
                    {selectedDirection}
                    <X className="h-3 w-3" />
                  </button>
                )}
              </div>
              <div className="flex items-center gap-2">
                <span className="font-mono-num hidden text-[11px] text-ink2 xl:inline">
                  点评 {payload?.total_reviews ?? 0} · 方向 {payload?.total_directions ?? 0} · 个股{" "}
                  {payload?.total_stocks ?? 0}
                </span>
                {searchBox}
              </div>
            </>
          }
          mobileFilterPanel={
            <div className="space-y-2.5 text-[11px]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-ink2">统计窗口</span>
                {windowControls}
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-ink2">风险过滤</span>
                {highRiskButton}
              </div>
              <div className="space-y-1">
                <span className="font-semibold text-ink2">关键词检索</span>
                {searchBox}
              </div>
              <div className="font-mono-num text-[10px] text-ink2">
                真实点评 {payload?.total_reviews ?? 0} 条 · 方向 {payload?.total_directions ?? 0} · 个股{" "}
                {payload?.total_stocks ?? 0}
              </div>
            </div>
          }
        />
      )}

      {isError && (
        <p role="status" className="bg-rail px-3 py-1 text-xs text-ink2">
          热议数据读取失败，请刷新重试。
        </p>
      )}

      {/* Mobile (< lg) segmented pane switcher: eliminates 20-card vertical stacking */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-hairline bg-panel px-2.5 py-1.5 lg:hidden">
        <div
          role="group"
          aria-label="热议榜单切换"
          className="grid flex-1 grid-cols-2 rounded-subtle border border-hairline bg-subtle p-0.5 text-xs"
        >
          <button
            type="button"
            aria-pressed={mobilePane === "directions"}
            onClick={() => setMobilePane("directions")}
            className={`inline-flex items-center justify-center gap-1 rounded-subtle py-1 font-semibold ${
              mobilePane === "directions" ? "bg-panel text-optic" : "text-ink2"
            }`}
          >
            <Flame className="h-3.5 w-3.5 text-up" />
            热议方向 <span className="font-mono-num text-[10px]">({filteredDirections.length})</span>
          </button>
          <button
            type="button"
            aria-pressed={mobilePane === "stocks"}
            onClick={() => setMobilePane("stocks")}
            className={`inline-flex items-center justify-center gap-1 rounded-subtle py-1 font-semibold ${
              mobilePane === "stocks" ? "bg-panel text-optic" : "text-ink2"
            }`}
          >
            <TrendingUp className="h-3.5 w-3.5 text-optic" />
            热议个股 <span className="font-mono-num text-[10px]">({filteredStocks.length})</span>
          </button>
        </div>
        {selectedDirection && (
          <button
            type="button"
            onClick={() => setSelectedDirection(null)}
            className="inline-flex shrink-0 items-center gap-1 rounded-subtle border border-optic/50 bg-optic/15 px-2 py-1 text-[11px] font-semibold text-optic"
          >
            {selectedDirection}
            <X className="h-3 w-3" />
          </button>
        )}
      </div>

      {/* Dual-Pane Rankings */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-2 p-2 lg:grid-cols-12 lg:overflow-hidden">
        {/* Left: Hot Directions Leaderboard */}
        <KolDirectionRankings
          loading={loading}
          filteredDirections={filteredDirections}
          selectedDirection={selectedDirection}
          setSelectedDirection={handleSelectDirection}
          inspectStock={inspectStock}
          className={mobilePane === "directions" ? "flex" : "hidden lg:flex"}
        />

        {/* Right: Hot Stocks Leaderboard */}
        <div
          className={`panel-card min-h-0 flex-col gap-2 p-3 lg:col-span-7 lg:flex ${
            mobilePane === "stocks" ? "flex" : "hidden"
          }`}
        >
          <div className="flex items-center justify-between border-b border-hairline pb-2">
            <div className="flex items-center gap-1.5 font-bold text-ink1">
              <TrendingUp className="h-4 w-4 text-optic" />
              {selectedDirection ? `${selectedDirection} · 热议个股榜` : "热议个股共识榜"}
            </div>
            <span className="font-mono-num text-[11px] text-ink2">
              共 {filteredStocks.length} 只上榜标的
            </span>
          </div>

          <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
            {loading ? (
              <div className="py-10 text-center text-ink2">汇总个股共识中...</div>
            ) : filteredStocks.length === 0 ? (
              <div className="py-10 text-center text-ink2">暂无符合条件的个股讨论记录</div>
            ) : (
              filteredStocks.map((st) => (
                <KolHotStockCard
                  key={st.symbol}
                  stock={st}
                  isExpanded={expandedSymbol === st.symbol}
                  inWatch={watchSet.has(st.symbol.toUpperCase())}
                  inPlan={planSet.has(st.symbol.toUpperCase())}
                  hiddenPlan={hiddenPlan}
                  addingWatch={addingSymbol === st.symbol}
                  stocksQueue={stocksQueue}
                  onInspectStock={inspectStock}
                  onInspectAuthor={onInspectAuthor}
                  onToggleExpand={() =>
                    setExpandedSymbol((prev) => (prev === st.symbol ? null : st.symbol))
                  }
                  onAddWatchlist={() => void handleAddWatchlist(st.symbol, st.stock_name)}
                  onAddPlan={() => handleAddPlan(st.symbol, st.stock_name)}
                  onDeduce={() =>
                    router.push(`/review?tab=deduction&symbol=${encodeURIComponent(st.symbol)}`)
                  }
                  onAskStock={onAskStock}
                />
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
