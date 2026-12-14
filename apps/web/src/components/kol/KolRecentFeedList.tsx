"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CandlestickChart,
  ExternalLink,
  Flame,
  MessageSquare,
  MessageSquareQuote,
  Search,
  Star,
  Users,
  X,
} from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { KolReviewItem, KolReviewStance, KolStanceCounts } from "@/types/terminal";
import {
  filterAndSortStockGroups,
  formatShortReviewTime,
  groupReviewsByStock,
  type KolFeedSortMode,
  type KolFeedStanceFilter,
} from "./kolFeedHelpers";

function stanceBadge(stance: KolReviewStance) {
  if (stance === "BULL") return { label: "看多", cls: "border-up/50 bg-up/15 text-up" };
  if (stance === "PULLBACK") return { label: "低吸", cls: "border-gold/50 bg-gold/15 text-gold" };
  if (stance === "BEAR") return { label: "避险", cls: "border-down/50 bg-down/15 text-down" };
  return { label: "分歧", cls: "border-hairline bg-subtle text-ink2" };
}

function reliabilityStyle(tag: string) {
  if (tag === "反向明灯") return "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn";
  if (tag === "实盘强手") return "border-up/45 bg-up/15 text-up";
  if (tag === "稳健观察") return "border-gold/45 bg-gold/15 text-gold";
  return "border-hairline bg-subtle text-ink2";
}

function safeHttpUrl(url: string): string | null {
  const clean = String(url || "").trim();
  return clean.startsWith("https://") || clean.startsWith("http://") ? clean : null;
}

function MiniStanceBar({ counts }: { counts: KolStanceCounts }) {
  const total = Math.max(1, counts.BULL + counts.PULLBACK + counts.DIVERGE + counts.BEAR);
  const pct = (v: number) => `${Math.round((v / total) * 100)}%`;
  return (
    <div className="space-y-1">
      <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-subtle">
        {counts.BULL > 0 && <div className="bg-up" style={{ width: pct(counts.BULL) }} />}
        {counts.PULLBACK > 0 && <div className="bg-gold" style={{ width: pct(counts.PULLBACK) }} />}
        {counts.DIVERGE > 0 && (
          <div className="bg-ink2/50" style={{ width: pct(counts.DIVERGE) }} />
        )}
        {counts.BEAR > 0 && <div className="bg-down" style={{ width: pct(counts.BEAR) }} />}
      </div>
      <div className="font-mono-num flex flex-wrap gap-2 text-[10px] text-ink2">
        {counts.BULL > 0 && <span className="text-up">看多 {counts.BULL}</span>}
        {counts.PULLBACK > 0 && <span className="text-gold">低吸 {counts.PULLBACK}</span>}
        {counts.DIVERGE > 0 && <span>分歧 {counts.DIVERGE}</span>}
        {counts.BEAR > 0 && <span className="text-down">避险 {counts.BEAR}</span>}
      </div>
    </div>
  );
}

const STANCE_FILTERS: Array<{ id: KolFeedStanceFilter; label: string }> = [
  { id: "ALL", label: "全部" },
  { id: "BULL", label: "看多" },
  { id: "PULLBACK", label: "低吸" },
  { id: "DIVERGE", label: "分歧" },
  { id: "BEAR", label: "避险" },
];

export function KolRecentFeedList({
  reviews,
  loading,
  onSelectStock,
  onInspectStock,
  onInspectAuthor,
  onAskStock,
}: {
  reviews: KolReviewItem[];
  loading: boolean;
  onSelectStock: (symbol: string) => void;
  onInspectStock?: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onInspectAuthor?: (authorId: string) => void;
  onAskStock?: (symbol: string, stockName: string) => void;
}) {
  const accessToken = useAuthStore((s) => s.accessToken);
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
    if (!accessToken) {
      pushToast({ title: "请先登录后再加入自选股", tone: "info" });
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

  if (loading) {
    return (
      <div className="panel-card py-12 text-center text-xs text-ink2">
        正在按股票聚合最新真人实盘点评...
      </div>
    );
  }

  if (allGroups.length === 0) {
    return (
      <div className="panel-card py-12 text-center text-xs text-ink2">
        暂未收录真人公开个股点评，可稍后刷新或在管理员面板触发一次同步。
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      {/* Compact Toolbar */}
      <div className="panel-card flex shrink-0 flex-wrap items-center justify-between gap-2 px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 rounded border border-hairline bg-subtle p-0.5 text-[11px]">
            {STANCE_FILTERS.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => setStance(f.id)}
                className={`rounded px-2 py-0.5 font-semibold transition-colors ${
                  stance === f.id ? "bg-panel text-optic" : "text-ink2 hover:text-ink1"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>

          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as KolFeedSortMode)}
            className="rounded border border-hairline bg-subtle px-2 py-1 text-[11px] font-semibold text-ink1 outline-none focus:border-optic"
          >
            <option value="latest">按最新点评</option>
            <option value="most_discussed">按最多人谈</option>
            <option value="bull_consensus">按看多共识</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono-num text-[10.5px] text-ink2">
            共 {visibleGroups.length} 只股 · {totalHumanReviews} 条真人点评
          </span>
          <div className="relative w-52">
            <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-ink2" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜股票 / 代码 / 选手"
              className="w-full rounded border border-hairline bg-subtle py-1 pl-7 pr-6 text-[11px] text-ink1 outline-none focus:border-optic"
            />
            {search && (
              <button
                type="button"
                onClick={() => setSearch("")}
                aria-label="清空搜索"
                className="absolute right-1.5 top-1.5 text-ink2 hover:text-ink1"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Left-Stock Right-Reviews Master-Detail Split */}
      {visibleGroups.length === 0 ? (
        <div className="panel-card py-12 text-center text-xs text-ink2">
          没有符合当前筛选条件的个股点评，试试重置立场或搜索词。
        </div>
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 overflow-hidden lg:grid-cols-12">
          {/* Left 5 Cols: Grouped Stock List */}
          <section className="panel-card flex min-h-0 flex-col gap-2 p-3 lg:col-span-5">
            <div className="flex shrink-0 items-center justify-between border-b border-hairline pb-2">
              <span className="font-bold text-ink1">按股归并清单</span>
              <span className="text-[10.5px] text-ink2">点选左侧查看同股全部观点</span>
            </div>

            <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
              {visibleGroups.map((g) => {
                const active = activeGroup?.symbol === g.symbol;
                return (
                  <button
                    key={g.symbol}
                    type="button"
                    onClick={() => setSelectedSymbol(g.symbol)}
                    className={`w-full rounded-xl border p-3 text-left transition-colors ${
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
                        <span className="font-mono-num shrink-0 text-[10.5px] text-ink2">
                          {g.symbol.split(".")[0]}
                        </span>
                        {g.hasHotRankBadge && (
                          <span className="inline-flex shrink-0 items-center gap-0.5 rounded border border-up/40 bg-up/12 px-1.5 py-0.5 text-[9.5px] font-semibold text-up">
                            <Flame className="h-2.5 w-2.5" />
                            人气上榜
                          </span>
                        )}
                      </div>
                      <span className="font-mono-num shrink-0 text-[10.5px] text-ink2">
                        {formatShortReviewTime(g.latestPublishedAt, "")}
                      </span>
                    </div>

                    <div className="mt-2">
                      <MiniStanceBar counts={g.stanceCounts} />
                    </div>

                    <div className="mt-2 flex items-center justify-between gap-2 border-t border-hairline/60 pt-1.5 text-[10.5px] text-ink2">
                      <span className="inline-flex items-center gap-1 font-medium text-ink1">
                        <Users className="h-3 w-3 text-optic" />
                        {g.uniqueAuthors.length} 位选手 · {g.reviews.length} 条
                      </span>
                      <span className="truncate">
                        {g.uniqueAuthors.slice(0, 3).join("、")}
                        {g.uniqueAuthors.length > 3 ? ` 等` : ""}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </section>

          {/* Right 7 Cols: All Human Reviews for Selected Stock */}
          <section className="panel-card flex min-h-0 flex-col overflow-hidden p-3 lg:col-span-7">
            {activeGroup && (
              <>
                <div className="shrink-0 space-y-2 border-b border-hairline pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        data-preview-symbol={activeGroup.symbol} data-stock-name={activeGroup.stockName}
                        onClick={() => inspectStock(activeGroup.symbol, feedStockQueue)}
                        title="点击原地查看个股K线与情报详情"
                        className="text-base font-bold text-ink1 hover:text-optic hover:underline"
                      >
                        {activeGroup.stockName}
                      </button>
                      <span className="font-mono-num text-xs text-ink2">{activeGroup.symbol}</span>
                      <span className="font-mono-num rounded bg-subtle px-2 py-0.5 text-[10.5px] text-ink1">
                        {activeGroup.uniqueAuthors.length} 位真人选手 · {activeGroup.reviews.length} 条点评
                      </span>
                      {activeGroup.hasHotRankBadge && (
                        <span
                          title={activeGroup.hotRankNote || "命中实时人气热榜"}
                          className="inline-flex items-center gap-1 rounded border border-up/45 bg-up/15 px-2 py-0.5 text-[10.5px] font-semibold text-up"
                        >
                          <Flame className="h-3 w-3" />
                          人气上榜
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        data-preview-symbol={activeGroup.symbol} data-stock-name={activeGroup.stockName}
                        onClick={() => inspectStock(activeGroup.symbol, feedStockQueue)}
                        className="inline-flex items-center gap-1 rounded border border-optic/45 bg-optic/10 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                        title="原地查看个股K线、筹码与情报"
                      >
                        <CandlestickChart className="h-3.5 w-3.5" />
                        个股详情
                      </button>
                      <FollowToggleButton
                        targetType="STOCK"
                        targetKey={activeGroup.symbol}
                        targetName={activeGroup.stockName}
                        size="xs"
                      />
                      <button
                        type="button"
                        data-preview-symbol={activeGroup.symbol} data-stock-name={activeGroup.stockName}
                        onClick={() => onSelectStock(activeGroup.symbol)}
                        className="hidden items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] font-semibold text-ink2 hover:border-optic hover:text-ink1 xl:inline-flex"
                        title="跳转全屏实盘看盘"
                      >
                        看K线
                      </button>
                      <button
                        type="button"
                        disabled={addingSymbol === activeGroup.symbol}
                        onClick={() =>
                          void handleAddWatchlist(activeGroup.symbol, activeGroup.stockName)
                        }
                        className={`inline-flex items-center gap-1 rounded border px-2.5 py-1 text-[11px] font-semibold ${
                          watchSet.has(activeGroup.symbol)
                            ? "border-gold/50 bg-gold/15 text-gold"
                            : "border-hairline bg-subtle text-ink1 hover:border-gold"
                        }`}
                      >
                        <Star className="h-3.5 w-3.5 text-gold" />
                        {watchSet.has(activeGroup.symbol) ? "已自选" : "加自选"}
                      </button>
                      {onAskStock && (
                        <button
                          type="button"
                          onClick={() => onAskStock(activeGroup.symbol, activeGroup.stockName)}
                          className="inline-flex items-center gap-1 rounded bg-optic px-2.5 py-1 text-[11px] font-bold text-slate-950 hover:opacity-90"
                        >
                          <MessageSquare className="h-3.5 w-3.5" />
                          问参谋
                        </button>
                      )}
                    </div>
                  </div>

                  <MiniStanceBar counts={activeGroup.stanceCounts} />
                </div>

                <div className="mt-3 min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1">
                  {activeGroup.reviews.map((rev) => {
                    const sb = stanceBadge(rev.stance);
                    const extUrl = safeHttpUrl(rev.source_url);
                    const sc = rev.scorecard;
                    const relTag = sc?.reliability_tag || "";
                    return (
                      <article
                        key={rev.review_id}
                        className="space-y-2 rounded-xl border border-hairline/80 bg-subtle/40 p-3"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {rev.author_id && onInspectAuthor ? (
                              <button
                                type="button"
                                onClick={() => onInspectAuthor(rev.author_id!)}
                                className="text-[12.5px] font-bold text-optic hover:underline"
                                title="点击查看该选手 30 日胜率档案"
                              >
                                {rev.author_name}
                              </button>
                            ) : (
                              <span className="text-[12.5px] font-bold text-ink1">
                                {rev.author_name}
                              </span>
                            )}
                            <span className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${sb.cls}`}>
                              {sb.label}
                            </span>
                            <FollowToggleButton
                              targetType="KOL"
                              targetKey={rev.author_id || rev.author_name}
                              targetName={rev.author_name}
                              size="xs"
                              className="!py-0.5 !px-1.5 !text-[10px]"
                            />
                            {sc && sc.verified_calls > 0 && (
                              <span
                                className={`font-mono-num rounded border px-1.5 py-0.5 text-[10px] font-semibold ${reliabilityStyle(
                                  relTag
                                )}`}
                              >
                                {relTag} · 胜率 {sc.t1_win_rate.toFixed(0)}%
                              </span>
                            )}
                          </div>

                          <span className="font-mono-num flex items-center gap-1 text-[10.5px] text-ink2">
                            <MessageSquareQuote className="h-3 w-3 text-gold" />
                            {rev.source_platform} ·{" "}
                            {formatShortReviewTime(rev.published_at, rev.trade_date)}
                          </span>
                        </div>

                        <p className="text-xs leading-relaxed text-ink1">{rev.summary_text}</p>

                        {(rev.key_levels_text || rev.crosscheck_note) && (
                          <div className="space-y-0.5 text-[11px]">
                            {rev.key_levels_text && (
                              <div className="font-mono-num text-gold">
                                关键锚定：{rev.key_levels_text}
                              </div>
                            )}
                            {rev.crosscheck_note && (
                              <div className="text-ink2">{rev.crosscheck_note}</div>
                            )}
                          </div>
                        )}

                        <div className="flex items-center justify-between gap-2 border-t border-hairline/60 pt-1.5 text-[10.5px] text-ink2">
                          <div className="font-mono-num flex items-center gap-3">
                            {rev.t1_close_pct !== null ? (
                              <span
                                className={`font-semibold ${
                                  rev.t1_close_pct >= 0 ? "text-up" : "text-down"
                                }`}
                              >
                                次日 {fmtPct(rev.t1_close_pct)}
                              </span>
                            ) : (
                              <span>待次日收盘验真</span>
                            )}
                            {rev.t3_close_pct !== null && (
                              <span
                                className={`font-semibold ${
                                  rev.t3_close_pct >= 0 ? "text-up" : "text-down"
                                }`}
                              >
                                3日 {fmtPct(rev.t3_close_pct)}
                              </span>
                            )}
                          </div>

                          {extUrl && (
                            <a
                              href={extUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex shrink-0 items-center gap-0.5 text-optic hover:underline"
                            >
                              查看原帖
                              <ExternalLink className="h-3 w-3" />
                            </a>
                          )}
                        </div>
                      </article>
                    );
                  })}
                </div>
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
