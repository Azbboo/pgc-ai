"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  CandlestickChart,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Plus,
  Search,
  ShieldAlert,
  Star,
  TrendingUp,
  X,
} from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useQuery } from "@tanstack/react-query";
import { kolRankingsQuery } from "@/lib/workspaceQueries";
import { KolDirectionRankings, StanceDistributionBar } from "./KolDirectionRankings";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  KolHotDirectionItem,
  KolHotStockItem,
} from "@/types/terminal";

import { safeHttpUrl, stanceBadge } from "./kolPresentation";

interface KolHotRankingsPanelProps {
  onInspectAuthor: (authorId: string) => void;
  onInspectStock?: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
}

function tierBadgeClass(tier: string) {
  if (tier === "S") return "border-gold/50 bg-gold/15 text-gold";
  if (tier === "A") return "border-optic/50 bg-optic/15 text-optic";
  return "border-hairline bg-subtle text-ink2";
}

export function KolHotRankingsPanel({
  onInspectAuthor,
  onInspectStock,
}: KolHotRankingsPanelProps) {
  const router = useRouter();
  const accessToken = useAuthStore((s) => s.accessToken);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const inspectStock = onInspectStock ?? openQuickView;
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [days, setDays] = useState<1 | 3 | 7>(3);
  const [hideHighRisk, setHideHighRisk] = useState(false);
  const [search, setSearch] = useState("");
  const [selectedDirection, setSelectedDirection] = useState<string | null>(null);
  const [expandedSymbol, setExpandedSymbol] = useState<string | null>(null);
  const [addingSymbol, setAddingSymbol] = useState<string | null>(null);
  const owner = useAuthStore((s) => s.accessToken ? s.authUser?.user_id ?? null : null);
  const { data: payload, isLoading: loading, isError } = useQuery(kolRankingsQuery(owner, accessToken, days, hideHighRisk));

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
      if (selectedDirection && !st.directions.includes(selectedDirection)) {
        return false;
      }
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

  const handleOpenWatch = (symbol: string) => {
    selectStock(symbol);
    setActiveView("watch");
    router.push("/");
  };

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

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      {isError && <p role="status">热议数据读取失败，请刷新重试。</p>}
      <div className="panel-card flex flex-wrap items-center justify-between gap-2 px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 rounded-subtle border border-hairline bg-subtle p-0.5 text-[11px]">
            {([1, 3, 7] as const).map((w) => (
              <button
                key={w}
                type="button"
                onClick={() => setDays(w)}
                className={`font-mono-num rounded-subtle px-2 py-0.5 font-semibold ${
                  days === w ? "bg-panel text-optic" : "text-ink2 hover:text-ink1"
                }`}
              >
                {w === 1 ? "今日" : `近${w}日`}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setHideHighRisk((v) => !v)}
            className={`inline-flex items-center gap-1 rounded-subtle border px-2 py-1 text-[11px] font-semibold ${
              hideHighRisk
                ? "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn"
                : "border-hairline bg-subtle text-ink2 hover:text-ink1"
            }`}
          >
            <ShieldAlert className="h-3.5 w-3.5" />
            {hideHighRisk ? "已过滤高危吹票" : "过滤高危吹票"}
          </button>

          {selectedDirection && (
            <button
              type="button"
              onClick={() => setSelectedDirection(null)}
              className="inline-flex items-center gap-1 rounded-subtle border border-optic/50 bg-optic/15 px-2 py-0.5 text-[11px] font-semibold text-optic"
            >
              当前方向：{selectedDirection}
              <X className="h-3 w-3" />
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono-num text-[11px] text-ink2">
            真实点评 {payload?.total_reviews ?? 0} 条 · 方向 {payload?.total_directions ?? 0} · 个股{" "}
            {payload?.total_stocks ?? 0}
          </span>
          <div className="relative w-48">
            <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-ink2" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜方向 / 代码 / 选手"
              className="w-full rounded-subtle border border-hairline bg-subtle py-1 pl-7 pr-2 text-[11px] text-ink1 outline-none focus:border-optic"
            />
          </div>
        </div>
      </div>

      {/* Dual-Pane Rankings */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-12">
        {/* Left: Hot Directions Leaderboard */}
        <KolDirectionRankings
          loading={loading} filteredDirections={filteredDirections} selectedDirection={selectedDirection}
          setSelectedDirection={setSelectedDirection} inspectStock={inspectStock}
        />

        {/* Right: Hot Stocks Leaderboard */}
        <div className="panel-card flex min-h-0 flex-col gap-2 p-3 lg:col-span-7">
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
              filteredStocks.map((st) => {
                const isExpanded = expandedSymbol === st.symbol;
                const inWatch = watchSet.has(st.symbol.toUpperCase());
                return (
                  <div
                    key={st.symbol}
                    className="rounded-subtle border border-hairline bg-subtle/35 p-2.5"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono-num inline-flex h-5 w-5 items-center justify-center rounded-subtle bg-panel text-[11px] font-bold text-ink1">
                            {st.rank}
                          </span>
                          <button
                            type="button"
                            data-preview-symbol={st.symbol}
                            onClick={() => inspectStock(st.symbol, stocksQueue)}
                            title="个股走势与情报"
                            className="text-[13px] font-bold text-ink1 hover:text-optic hover:underline"
                          >
                            {st.stock_name}
                          </button>
                          <span className="font-mono-num text-[11px] text-ink2">{st.symbol}</span>
                          {st.latest_close > 0 && (
                            <span className="font-mono-num text-[11px] text-ink1">
                              {fmtPrice(st.latest_close)}{" "}
                              <b className={st.pct_chg >= 0 ? "text-up" : "text-down"}>
                                {fmtPct(st.pct_chg)}
                              </b>
                            </span>
                          )}
                          {st.consec_boards >= 2 && (
                            <span className="font-mono-num rounded-subtle border border-up/50 bg-up/15 px-1 py-0.5 text-[11px] font-bold text-up">
                              {st.consec_boards}板
                            </span>
                          )}
                          <span className="rounded-subtle border border-optic/40 bg-optic/10 px-1.5 py-0.5 text-[10px] text-optic">
                            {st.primary_direction}
                          </span>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-ink2">
                          <span className="font-mono-num font-semibold text-gold">
                            热度 {fmtPrice(st.consensus_score, 1)}
                          </span>
                          <span>·</span>
                          <span className="font-mono-num">
                            {st.unique_authors} 选手（S·A {st.sa_author_count}）· {st.mention_count} 评
                          </span>
                          {st.risk_flags.map((rf) => (
                            <span
                              key={rf}
                              className="inline-flex items-center gap-0.5 rounded-subtle border border-purpleWarn/50 bg-purpleWarn/15 px-1.5 py-0.5 text-[11px] font-semibold text-purpleWarn"
                            >
                              <AlertTriangle className="h-2.5 w-2.5" />
                              {rf}
                            </span>
                          ))}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                        <button
                          type="button"
                          data-preview-symbol={st.symbol}
                          onClick={() => inspectStock(st.symbol, stocksQueue)}
                          className="inline-flex items-center gap-1 rounded-subtle border border-optic/50 bg-optic/10 px-2 py-1 font-semibold text-optic hover:bg-optic/20"
                          title="查看K线与个股详情（支持一键切全屏看盘）"
                        >
                          <CandlestickChart className="h-3 w-3" />
                          详情
                        </button>
                        <FollowToggleButton
                          targetType="STOCK"
                          targetKey={st.symbol}
                          targetName={st.stock_name}
                          size="xs"
                        />
                        <button
                          type="button"
                          onClick={() => handleOpenWatch(st.symbol)}
                          className="hidden items-center gap-1 rounded-subtle border border-hairline bg-panel px-2 py-1 text-ink2 hover:border-optic/60 hover:text-ink1 xl:inline-flex"
                          title="跳转全屏实盘看盘"
                        >
                          看盘
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedSymbol((prev) => (prev === st.symbol ? null : st.symbol))
                          }
                          className="inline-flex items-center gap-1 rounded-subtle border border-hairline bg-panel px-2 py-1 text-ink1 hover:border-optic/60"
                        >
                          原评 <span className="font-mono-num">({st.reviews.length})</span>
                          {isExpanded ? (
                            <ChevronUp className="h-3 w-3" />
                          ) : (
                            <ChevronDown className="h-3 w-3" />
                          )}
                        </button>
                        <button
                          type="button"
                          disabled={addingSymbol === st.symbol}
                          onClick={() => void handleAddWatchlist(st.symbol, st.stock_name)}
                          className={`inline-flex items-center gap-1 rounded-subtle border px-2 py-1 font-semibold ${
                            inWatch
                              ? "border-gold/50 bg-gold/15 text-gold"
                              : "border-hairline bg-panel text-ink1 hover:border-gold/60 hover:text-gold"
                          }`}
                        >
                          {inWatch ? (
                            <>
                              <Star className="h-3 w-3 fill-current" />
                              已自选
                            </>
                          ) : (
                            <>
                              <Plus className="h-3 w-3" />
                              加自选
                            </>
                          )}
                        </button>
                      </div>
                    </div>

                    {/* Stance bar & Top Authors */}
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap gap-1">
                        {st.top_authors.map((a, idx) => {
                          const sm = stanceBadge(a.stance);
                          return (
                            <button
                              key={`${a.author_name}-${idx}`}
                              type="button"
                              disabled={!a.author_id}
                              onClick={() => a.author_id && onInspectAuthor(a.author_id)}
                              className={`inline-flex items-center gap-1 rounded-subtle border px-1.5 py-0.5 text-[10px] ${tierBadgeClass(
                                a.tier
                              )} ${a.author_id ? "cursor-pointer hover:opacity-85" : "cursor-default"}`}
                              title={a.author_id ? "选手战绩与点评" : a.author_name}
                            >
                              <span className="font-mono-num font-bold">{a.tier}</span>
                              <span>{a.author_name}</span>
                              <span className={`rounded-subtle px-1 text-[11px] ${sm.cls}`}>{sm.label}</span>
                              {a.reliability_tag === "反向明灯" && (
                                <span className="text-purpleWarn">·明灯</span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                      <StanceDistributionBar counts={st.stance_counts} />
                    </div>

                    {/* Expanded Excerpts */}
                    {isExpanded && (
                      <div className="mt-2.5 space-y-1.5 border-t border-hairline pt-2">
                        {st.reviews.map((rv) => {
                          const sm = stanceBadge(rv.stance);
                          const extUrl = safeHttpUrl(rv.source_url);
                          return (
                            <div
                              key={rv.review_id}
                              className="rounded-subtle border border-hairline/70 bg-panel/70 p-2 text-[11px]"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-1.5">
                                <div className="flex items-center gap-1.5">
                                  <span className={`rounded-subtle border px-1 py-0.5 text-[11px] font-bold ${sm.cls}`}>
                                    {sm.label}
                                  </span>
                                  <span className="font-semibold text-ink1">
                                    {rv.author_tier} · {rv.author_name}
                                  </span>
                                  <span className="rounded-subtle bg-subtle px-1 py-0.5 text-[11px] text-ink2">
                                    {rv.source_platform}
                                  </span>
                                </div>
                                <div className="flex items-center gap-2 text-[10px] text-ink2">
                                  <span className="font-mono-num">{rv.published_at || rv.trade_date}</span>
                                  {extUrl && (
                                    <a
                                      href={extUrl}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="inline-flex items-center gap-0.5 text-optic hover:underline"
                                    >
                                      原帖
                                      <ExternalLink className="h-2.5 w-2.5" />
                                    </a>
                                  )}
                                </div>
                              </div>
                              <p className="mt-1 leading-relaxed text-ink1/90">{rv.summary_text}</p>
                              {(rv.key_levels_text || rv.crosscheck_grade) && (
                                <div className="mt-1 flex flex-wrap gap-2 text-[10px]">
                                  {rv.key_levels_text && (
                                    <span className="text-gold">关键位：{rv.key_levels_text}</span>
                                  )}
                                  {rv.crosscheck_grade && (
                                    <span className="text-purpleWarn">
                                      盘面校验：{rv.crosscheck_grade}
                                      {rv.crosscheck_note ? `（${rv.crosscheck_note}）` : ""}
                                    </span>
                                  )}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
