"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangle,
  CandlestickChart,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Flame,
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
import { kolApi } from "@/lib/kolApi";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  KolHotDirectionItem,
  KolHotRankingsPayload,
  KolHotStockItem,
  KolReviewStance,
  KolStanceCounts,
} from "@/types/terminal";

interface KolHotRankingsPanelProps {
  onInspectAuthor: (authorId: string) => void;
  onInspectStock?: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
}

function stanceMeta(stance: KolReviewStance) {
  if (stance === "BULL") return { label: "看多", cls: "border-up/50 bg-up/15 text-up" };
  if (stance === "PULLBACK") return { label: "低吸", cls: "border-gold/50 bg-gold/15 text-gold" };
  if (stance === "BEAR") return { label: "避险", cls: "border-down/50 bg-down/15 text-down" };
  return { label: "分歧", cls: "border-hairline bg-subtle text-ink2" };
}

function tierBadgeClass(tier: string) {
  if (tier === "S") return "border-gold/50 bg-gold/15 text-gold";
  if (tier === "A") return "border-optic/50 bg-optic/15 text-optic";
  return "border-hairline bg-subtle text-ink2";
}

function safeHttpUrl(url: string): string | null {
  const clean = String(url || "").trim();
  return clean.startsWith("https://") || clean.startsWith("http://") ? clean : null;
}

function StanceDistributionBar({ counts }: { counts: KolStanceCounts }) {
  const total = Math.max(
    1,
    counts.BULL + counts.PULLBACK + counts.DIVERGE + counts.BEAR
  );
  const pct = (v: number) => `${Math.round((v / total) * 100)}%`;
  return (
    <div className="space-y-1">
      <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-subtle">
        {counts.BULL > 0 && <div className="bg-up" style={{ width: pct(counts.BULL) }} />}
        {counts.PULLBACK > 0 && <div className="bg-gold" style={{ width: pct(counts.PULLBACK) }} />}
        {counts.DIVERGE > 0 && <div className="bg-ink2/50" style={{ width: pct(counts.DIVERGE) }} />}
        {counts.BEAR > 0 && <div className="bg-down" style={{ width: pct(counts.BEAR) }} />}
      </div>
      <div className="font-mono-num flex flex-wrap gap-2 text-[10px] text-ink2">
        <span className="text-up">多{counts.BULL}</span>
        <span className="text-gold">吸{counts.PULLBACK}</span>
        <span>歧{counts.DIVERGE}</span>
        <span className="text-down">避{counts.BEAR}</span>
      </div>
    </div>
  );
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
  const [loading, setLoading] = useState(true);
  const [payload, setPayload] = useState<KolHotRankingsPayload | null>(null);

  const loadRankings = useCallback(async () => {
    setLoading(true);
    try {
      const res = await kolApi.getHotRankings(days, hideHighRisk, accessToken);
      setPayload(res);
    } catch {
      setPayload(null);
    } finally {
      setLoading(false);
    }
  }, [days, hideHighRisk, accessToken]);

  useEffect(() => {
    void loadRankings();
  }, [loadRankings]);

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
      {/* Filter Toolbar */}
      <div className="panel-card flex flex-wrap items-center justify-between gap-2 px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 rounded border border-hairline bg-subtle p-0.5 text-[11px]">
            {([1, 3, 7] as const).map((w) => (
              <button
                key={w}
                type="button"
                onClick={() => setDays(w)}
                className={`rounded px-2 py-0.5 font-semibold ${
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
            className={`inline-flex items-center gap-1 rounded border px-2 py-1 text-[11px] font-semibold ${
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
              className="inline-flex items-center gap-1 rounded border border-optic/50 bg-optic/15 px-2 py-0.5 text-[11px] font-semibold text-optic"
            >
              当前方向：{selectedDirection}
              <X className="h-3 w-3" />
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono-num text-[10.5px] text-ink2">
            真实点评 {payload?.total_reviews ?? 0} 条 · 方向 {payload?.total_directions ?? 0} · 个股{" "}
            {payload?.total_stocks ?? 0}
          </span>
          <div className="relative w-48">
            <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-ink2" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜方向 / 代码 / 选手"
              className="w-full rounded border border-hairline bg-subtle py-1 pl-7 pr-2 text-[11px] text-ink1 outline-none focus:border-optic"
            />
          </div>
        </div>
      </div>

      {/* Dual-Pane Rankings */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-12">
        {/* Left: Hot Directions Leaderboard */}
        <div className="panel-card flex min-h-0 flex-col gap-2 p-3 lg:col-span-5">
          <div className="flex items-center justify-between border-b border-hairline pb-2">
            <div className="flex items-center gap-1.5 font-bold text-ink1">
              <Flame className="h-4 w-4 text-up" />
              热议方向榜
            </div>
            <span className="text-[10.5px] text-ink2">点击方向筛选右侧个股</span>
          </div>

          <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
            {loading ? (
              <div className="py-10 text-center text-ink2">加载热议方向中...</div>
            ) : filteredDirections.length === 0 ? (
              <div className="py-10 text-center text-ink2">当前窗口暂无满足条件的热议方向</div>
            ) : (
              filteredDirections.map((d) => {
                const active = selectedDirection === d.direction_name;
                return (
                  <div
                    key={d.direction_name}
                    role="button"
                    tabIndex={0}
                    onClick={() =>
                      setSelectedDirection((prev) =>
                        prev === d.direction_name ? null : d.direction_name
                      )
                    }
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelectedDirection((prev) =>
                          prev === d.direction_name ? null : d.direction_name
                        );
                      }
                    }}
                    className={`w-full cursor-pointer rounded-lg border p-2.5 text-left transition-colors ${
                      active
                        ? "border-optic/60 bg-optic/10"
                        : "border-hairline bg-subtle/40 hover:border-hairline/80 hover:bg-subtle/80"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-1.5">
                        <span className="font-mono-num inline-flex h-5 w-5 shrink-0 items-center justify-center rounded bg-panel text-[10.5px] font-bold text-ink1">
                          {d.rank}
                        </span>
                        <span className="truncate font-bold text-ink1">{d.direction_name}</span>
                        <span className="shrink-0 rounded border border-hairline bg-panel px-1 py-0.5 text-[9.5px] text-ink2">
                          {d.direction_source}
                        </span>
                      </div>
                      <div className="font-mono-num flex shrink-0 items-center gap-2 text-[11px]">
                        {d.sector_gain_pct !== 0 && (
                          <span className={d.sector_gain_pct >= 0 ? "text-up" : "text-down"}>
                            {fmtPct(d.sector_gain_pct)}
                          </span>
                        )}
                        <span className="rounded bg-gold/15 px-1.5 py-0.5 font-bold text-gold">
                          热 {d.consensus_score.toFixed(1)}
                        </span>
                      </div>
                    </div>

                    <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-ink2">
                      <span className="font-mono-num">
                        {d.unique_authors} 位独立选手（S·A {d.sa_author_count}）· {d.stock_count} 只票 · {d.mention_count} 评
                      </span>
                      {d.risk_flags.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {d.risk_flags.map((rf) => (
                            <span
                              key={rf}
                              className="inline-flex items-center gap-0.5 rounded border border-purpleWarn/50 bg-purpleWarn/15 px-1 py-0.5 text-[9.5px] font-semibold text-purpleWarn"
                            >
                              <AlertTriangle className="h-2.5 w-2.5" />
                              {rf}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="mt-1.5">
                      <StanceDistributionBar counts={d.stance_counts} />
                    </div>

                    {d.leading_stocks.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1">
                        {d.leading_stocks.map((ls) => (
                          <button
                            key={ls.symbol}
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              inspectStock(ls.symbol, {
                                title: `${d.direction_name} · 核心龙头`,
                                items: d.leading_stocks.map((x) => ({
                                  symbol: x.symbol,
                                  name: x.stock_name,
                                })),
                              });
                            }}
                            title="点击查看个股K线与情报详情"
                            className="font-mono-num rounded border border-hairline bg-panel px-1.5 py-0.5 text-[10px] text-ink1 hover:border-optic hover:text-optic"
                          >
                            {ls.stock_name}{" "}
                            <span className={ls.pct_chg >= 0 ? "text-up" : "text-down"}>
                              {fmtPct(ls.pct_chg)}
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Right: Hot Stocks Leaderboard */}
        <div className="panel-card flex min-h-0 flex-col gap-2 p-3 lg:col-span-7">
          <div className="flex items-center justify-between border-b border-hairline pb-2">
            <div className="flex items-center gap-1.5 font-bold text-ink1">
              <TrendingUp className="h-4 w-4 text-optic" />
              {selectedDirection ? `${selectedDirection} · 热议个股榜` : "热议个股共识榜"}
            </div>
            <span className="font-mono-num text-[10.5px] text-ink2">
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
                    className="rounded-lg border border-hairline bg-subtle/35 p-2.5"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono-num inline-flex h-5 w-5 items-center justify-center rounded bg-panel text-[10.5px] font-bold text-ink1">
                            {st.rank}
                          </span>
                          <button
                            type="button"
                            data-preview-symbol={st.symbol}
                            onClick={() => inspectStock(st.symbol, stocksQueue)}
                            title="点击原地查看个股K线与情报详情"
                            className="text-[13px] font-bold text-ink1 hover:text-optic hover:underline"
                          >
                            {st.stock_name}
                          </button>
                          <span className="font-mono-num text-[10.5px] text-ink2">{st.symbol}</span>
                          {st.latest_close > 0 && (
                            <span className="font-mono-num text-[11px] text-ink1">
                              {fmtPrice(st.latest_close)}{" "}
                              <b className={st.pct_chg >= 0 ? "text-up" : "text-down"}>
                                {fmtPct(st.pct_chg)}
                              </b>
                            </span>
                          )}
                          {st.consec_boards >= 2 && (
                            <span className="font-mono-num rounded border border-up/50 bg-up/15 px-1 py-0.5 text-[9.5px] font-bold text-up">
                              {st.consec_boards}板
                            </span>
                          )}
                          <span className="rounded border border-optic/40 bg-optic/10 px-1.5 py-0.5 text-[10px] text-optic">
                            {st.primary_direction}
                          </span>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5 text-[10.5px] text-ink2">
                          <span className="font-mono-num font-semibold text-gold">
                            热度 {st.consensus_score.toFixed(1)}
                          </span>
                          <span>·</span>
                          <span className="font-mono-num">
                            {st.unique_authors} 选手（S·A {st.sa_author_count}）· {st.mention_count} 评
                          </span>
                          {st.risk_flags.map((rf) => (
                            <span
                              key={rf}
                              className="inline-flex items-center gap-0.5 rounded border border-purpleWarn/50 bg-purpleWarn/15 px-1.5 py-0.5 text-[9.5px] font-semibold text-purpleWarn"
                            >
                              <AlertTriangle className="h-2.5 w-2.5" />
                              {rf}
                            </span>
                          ))}
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5 text-[11px]">
                        <button
                          type="button"
                          data-preview-symbol={st.symbol}
                          onClick={() => inspectStock(st.symbol, stocksQueue)}
                          className="inline-flex items-center gap-1 rounded border border-optic/50 bg-optic/12 px-2 py-1 font-semibold text-optic hover:bg-optic/20"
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
                          className="hidden items-center gap-1 rounded border border-hairline bg-panel px-2 py-1 text-ink2 hover:border-optic/60 hover:text-ink1 xl:inline-flex"
                          title="跳转全屏实盘看盘"
                        >
                          看盘
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedSymbol((prev) => (prev === st.symbol ? null : st.symbol))
                          }
                          className="inline-flex items-center gap-1 rounded border border-hairline bg-panel px-2 py-1 text-ink1 hover:border-optic/60"
                        >
                          原评 ({st.reviews.length})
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
                          className={`inline-flex items-center gap-1 rounded border px-2 py-1 font-semibold ${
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
                          const sm = stanceMeta(a.stance);
                          return (
                            <button
                              key={`${a.author_name}-${idx}`}
                              type="button"
                              disabled={!a.author_id}
                              onClick={() => a.author_id && onInspectAuthor(a.author_id)}
                              className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] ${tierBadgeClass(
                                a.tier
                              )} ${a.author_id ? "cursor-pointer hover:opacity-85" : "cursor-default"}`}
                              title={a.author_id ? "点击查看该选手战绩与点评明细" : a.author_name}
                            >
                              <span className="font-mono-num font-bold">{a.tier}</span>
                              <span>{a.author_name}</span>
                              <span className={`rounded px-1 text-[9px] ${sm.cls}`}>{sm.label}</span>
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
                          const sm = stanceMeta(rv.stance);
                          const extUrl = safeHttpUrl(rv.source_url);
                          return (
                            <div
                              key={rv.review_id}
                              className="rounded border border-hairline/70 bg-panel/70 p-2 text-[11px]"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-1.5">
                                <div className="flex items-center gap-1.5">
                                  <span className={`rounded border px-1 py-0.5 text-[9.5px] font-bold ${sm.cls}`}>
                                    {sm.label}
                                  </span>
                                  <span className="font-semibold text-ink1">
                                    {rv.author_tier} · {rv.author_name}
                                  </span>
                                  <span className="rounded bg-subtle px-1 py-0.5 text-[9.5px] text-ink2">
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
