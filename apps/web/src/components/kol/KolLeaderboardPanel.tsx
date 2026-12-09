"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowLeft, Award, ExternalLink, Search, ShieldCheck, Trophy } from "lucide-react";
import { SeatLeaderboardPanel } from "@/components/deduction/SeatLeaderboardPanel";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import { kolApi } from "@/lib/kolApi";
import { fmtPct } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  KolAuthorDetailPayload,
  KolAuthorItem,
  KolReviewItem,
  KolReviewStance,
} from "@/types/terminal";
import { KolAdminPanel } from "./KolAdminPanel";
import { KolHotRankingsPanel } from "./KolHotRankingsPanel";
import { KolRecentFeedList } from "./KolRecentFeedList";
import { isSystemHotReview } from "./kolFeedHelpers";

type SubMode = "rankings" | "recent" | "leaderboard" | "admin";
type LeaderboardSource = "seats" | "kol";
type SortMode = "win_rate" | "avg_pct" | "calls";
type ReliabilityFilter = "ALL" | "实盘强手" | "稳健观察" | "反向明灯";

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

export function KolLeaderboardPanel({
  onBack,
  embedded = false,
  onAskStock,
  onInspectStock,
}: {
  onBack?: () => void;
  embedded?: boolean;
  onAskStock?: (symbol: string, stockName: string) => void;
  onInspectStock?: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
}) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const inspectStock = onInspectStock ?? openQuickView;

  const isAdmin = authUser?.role === "admin";
  const [subMode, setSubMode] = useState<SubMode>("rankings");
  const [leaderboardSource, setLeaderboardSource] = useState<LeaderboardSource>("seats");
  const [authors, setAuthors] = useState<KolAuthorItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<string>("");
  const [detail, setDetail] = useState<KolAuthorDetailPayload | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [reliabilityFilter, setReliabilityFilter] = useState<ReliabilityFilter>("ALL");
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState<SortMode>("win_rate");
  const [recentReviews, setRecentReviews] = useState<KolReviewItem[]>([]);
  const [loadingRecent, setLoadingRecent] = useState(true);

  const loadAuthors = useCallback(async () => {
    setLoading(true);
    setLoadingRecent(true);
    try {
      const [authRes, recRes] = await Promise.all([
        kolApi.listAuthors(!isAdmin, accessToken, !isAdmin),
        kolApi.listRecentReviews(80, false, accessToken).catch(() => ({ reviews: [], total: 0 })),
      ]);
      setAuthors(authRes.authors);
      setRecentReviews(recRes.reviews);
    } catch {
      // Keep empty list safely
    } finally {
      setLoading(false);
      setLoadingRecent(false);
    }
  }, [accessToken, isAdmin]);

  useEffect(() => {
    void loadAuthors();
  }, [loadAuthors]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    kolApi
      .getAuthorDetail(selectedId, accessToken)
      .then((res) => {
        if (!cancelled) setDetail(res);
      })
      .catch(() => {
        if (!cancelled) setDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, accessToken]);

  const activeLeaderboardAuthors = useMemo(
    () =>
      authors.filter(
        (a) =>
          (a.review_count ?? 0) > 0 ||
          (a.scorecard?.total_calls ?? 0) > 0 ||
          (a.scorecard?.verified_calls ?? 0) > 0
      ),
    [authors]
  );

  const filteredAuthors = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = activeLeaderboardAuthors.filter((a) => {
      const tag = a.scorecard?.reliability_tag || "样本积累中";
      if (reliabilityFilter !== "ALL" && tag !== reliabilityFilter) return false;
      if (
        q &&
        !a.display_name.toLowerCase().includes(q) &&
        !a.school_tag.toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
    list.sort((a, b) => {
      const sa = a.scorecard;
      const sb = b.scorecard;
      const hasA = (sa?.verified_calls ?? 0) > 0 ? 1 : 0;
      const hasB = (sb?.verified_calls ?? 0) > 0 ? 1 : 0;
      if (hasB !== hasA) return hasB - hasA;

      if (sortBy === "avg_pct") {
        const avgDiff = (sb?.t1_avg_pct ?? -999) - (sa?.t1_avg_pct ?? -999);
        if (avgDiff !== 0) return avgDiff;
      } else if (sortBy === "calls") {
        const callDiff = (sb?.verified_calls ?? 0) - (sa?.verified_calls ?? 0);
        if (callDiff !== 0) return callDiff;
      } else {
        const winDiff = (sb?.t1_win_rate ?? -1) - (sa?.t1_win_rate ?? -1);
        if (winDiff !== 0) return winDiff;
      }
      const totalDiff = (b.review_count ?? sb?.total_calls ?? 0) - (a.review_count ?? sa?.total_calls ?? 0);
      if (totalDiff !== 0) return totalDiff;
      return (a.tier === "S" ? 1 : a.tier === "A" ? 2 : 3) - (b.tier === "S" ? 1 : b.tier === "A" ? 2 : 3);
    });
    return list;
  }, [activeLeaderboardAuthors, reliabilityFilter, search, sortBy]);

  useEffect(() => {
    if (filteredAuthors.length === 0) return;
    if (!selectedId || !filteredAuthors.some((a) => a.author_id === selectedId)) {
      setSelectedId(filteredAuthors[0].author_id);
    }
  }, [filteredAuthors, selectedId]);

  const humanReviewsCount = useMemo(
    () => recentReviews.filter((r) => !isSystemHotReview(r)).length,
    [recentReviews]
  );

  const activeAuthor = detail?.author ?? authors.find((a) => a.author_id === selectedId) ?? null;
  const activeScorecard = detail?.scorecard ?? activeAuthor?.scorecard ?? null;

  const embeddedTabs: UnderlineTabItem<SubMode>[] = [
    { key: "rankings", label: "热议方向与个股", tone: "up" },
    {
      key: "recent",
      label: "最新实盘点评",
      badge: humanReviewsCount > 0 ? humanReviewsCount : null,
      tone: "optic",
    },
    {
      key: "leaderboard",
      label: "选手胜率榜",
      tone: "gold",
    },
    ...(isAdmin
      ? [
          {
            key: "admin" as const,
            label: "白名单与摘录管理",
            icon: <ShieldCheck className="h-3 w-3" />,
            tone: "gold" as const,
          },
        ]
      : []),
  ];

  return (
    <div
      className={
        embedded
          ? "flex h-full min-h-0 flex-col overflow-hidden text-xs"
          : "flex h-full min-h-0 flex-col gap-3 overflow-y-auto p-3 text-xs"
      }
    >
      {embedded ? (
        <UnderlineTabs
          size="sm"
          ariaLabel="选手热议子视图"
          items={embeddedTabs}
          activeKey={subMode}
          onChange={setSubMode}
          className="shrink-0 bg-panel/70 px-4"
          rightSlot={
            <span className="font-mono-num text-[11px] text-ink2">
              活跃博主 {activeLeaderboardAuthors.length} 位 · 龙虎榜游资实时联动
            </span>
          }
        />
      ) : (
        <div className="panel-card flex flex-wrap items-center justify-between gap-2 px-3 py-2">
          <div className="flex items-center gap-2">
            {onBack && (
              <button
                type="button"
                onClick={onBack}
                className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                返回作战室
              </button>
            )}
            <div className="flex items-center gap-1.5 font-bold text-ink1">
              <Trophy className="h-4 w-4 text-gold" />
              选手胜率榜与实战踪迹
            </div>
            <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
              活跃博主 {activeLeaderboardAuthors.length} 位
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-1 rounded border border-hairline bg-subtle p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setSubMode("rankings")}
              className={`rounded px-2.5 py-1 font-semibold ${
                subMode === "rankings" ? "bg-panel text-up" : "text-ink2 hover:text-ink1"
              }`}
            >
              热议方向与个股
            </button>
            <button
              type="button"
              onClick={() => setSubMode("recent")}
              className={`rounded px-2.5 py-1 font-semibold ${
                subMode === "recent" ? "bg-panel text-optic" : "text-ink2 hover:text-ink1"
              }`}
            >
              最新实盘点评 ({recentReviews.length})
            </button>
            <button
              type="button"
              onClick={() => setSubMode("leaderboard")}
              className={`rounded px-2.5 py-1 font-semibold ${
                subMode === "leaderboard" ? "bg-panel text-gold" : "text-ink2 hover:text-ink1"
              }`}
            >
              选手胜率榜
            </button>
            {isAdmin && (
              <button
                type="button"
                onClick={() => setSubMode("admin")}
                className={`inline-flex items-center gap-1 rounded px-2.5 py-1 font-semibold ${
                  subMode === "admin" ? "bg-panel text-gold" : "text-ink2 hover:text-ink1"
                }`}
              >
                <ShieldCheck className="h-3 w-3" />
                白名单与摘录管理
              </button>
            )}
          </div>
        </div>
      )}

      <div
        className={
          embedded
            ? `flex min-h-0 flex-1 flex-col p-3 ${
                subMode === "admin" ? "overflow-y-auto" : "overflow-hidden"
              }`
            : "flex min-h-0 flex-1 flex-col"
        }
      >
      {subMode === "admin" && isAdmin ? (
        <KolAdminPanel authors={authors} onChanged={() => void loadAuthors()} />
      ) : subMode === "rankings" ? (
        <KolHotRankingsPanel
          onInspectStock={inspectStock}
          onInspectAuthor={(aid) => {
            setSelectedId(aid);
            setLeaderboardSource("kol");
            setSubMode("leaderboard");
          }}
        />
      ) : subMode === "recent" ? (
        <KolRecentFeedList
          reviews={recentReviews}
          loading={loadingRecent}
          onInspectStock={inspectStock}
          onSelectStock={(sym) => {
            selectStock(sym);
            setActiveView("watch");
          }}
          onInspectAuthor={(aid) => {
            setSelectedId(aid);
            setLeaderboardSource("kol");
            setSubMode("leaderboard");
          }}
          onAskStock={onAskStock}
        />
      ) : (
        <div className="flex min-h-0 flex-1 flex-col gap-2.5 overflow-hidden">
          {/* Dual-track Source Switcher: Dragon-Tiger Seats vs Live Forum Bloggers */}
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline bg-panel px-3 py-1.5">
            <div className="flex items-center gap-1 rounded border border-hairline bg-subtle p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setLeaderboardSource("seats")}
                className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 font-semibold transition-colors ${
                  leaderboardSource === "seats"
                    ? "bg-panel text-gold shadow-sm"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                <Award className="h-3.5 w-3.5" />
                龙虎榜游资 / 席位
              </button>
              <button
                type="button"
                onClick={() => setLeaderboardSource("kol")}
                className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 font-semibold transition-colors ${
                  leaderboardSource === "kol"
                    ? "bg-panel text-optic shadow-sm"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                <Trophy className="h-3.5 w-3.5" />
                公开实盘博主 ({activeLeaderboardAuthors.length})
              </button>
            </div>
            <span className="text-[11px] text-ink2">
              {leaderboardSource === "seats"
                ? "按 10/30/60 日真实龙虎榜买方成交统计游资与营业部次日溢价、大面率及新晋猛席"
                : "按近 30 日公开实盘/复盘点评回填次日涨跌幅与胜率口碑"}
            </span>
          </div>

          {leaderboardSource === "seats" ? (
            <SeatLeaderboardPanel
              embedded
              onInspectStock={inspectStock}
              onSelectStock={(sym) => {
                selectStock(sym);
                setActiveView("watch");
              }}
            />
          ) : (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-12">
          {/* Left: Author leaderboard list */}
          <div className="panel-card flex min-h-0 flex-col gap-2 p-3 lg:col-span-5">
            <div className="flex flex-wrap items-center gap-1.5">
              {(["ALL", "实盘强手", "稳健观察", "反向明灯"] as const).map((rf) => (
                <button
                  key={rf}
                  type="button"
                  onClick={() => setReliabilityFilter(rf)}
                  className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${
                    reliabilityFilter === rf
                      ? "border-optic/50 bg-optic/15 text-optic"
                      : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                  }`}
                >
                  {rf === "ALL" ? "全部活跃" : rf}
                </button>
              ))}
              <div className="relative min-w-[120px] flex-1">
                <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-ink2" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="搜选手或流派..."
                  className="w-full rounded border border-hairline bg-subtle py-1 pl-7 pr-2 text-[11px] text-ink1 outline-none focus:border-optic"
                />
              </div>
              <select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as SortMode)}
                className="rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 outline-none focus:border-optic"
              >
                <option value="win_rate">按30日胜率</option>
                <option value="avg_pct">按次日均益</option>
                <option value="calls">按验真次数</option>
              </select>
            </div>

            {loading ? (
              <div className="py-10 text-center text-ink2">正在汇总选手近30日验真胜率...</div>
            ) : filteredAuthors.length === 0 ? (
              <div className="py-10 text-center text-ink2">未找到符合条件的跟踪选手</div>
            ) : (
              <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-1">
                {filteredAuthors.map((a) => {
                  const sc = a.scorecard;
                  const active = a.author_id === selectedId;
                  return (
                    <button
                      key={a.author_id}
                      type="button"
                      onClick={() => setSelectedId(a.author_id)}
                      className={`w-full rounded border p-2.5 text-left transition-colors ${
                        active
                          ? "border-optic/60 bg-optic/10"
                          : "border-hairline/80 bg-subtle/50 hover:border-hairline hover:bg-subtle"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span
                            className={`rounded border px-1 py-0.5 text-[9.5px] font-bold ${
                              a.tier === "S"
                                ? "border-up/50 bg-up/15 text-up"
                                : "border-gold/50 bg-gold/15 text-gold"
                            }`}
                          >
                            {a.tier}级
                          </span>
                          <span className="truncate font-bold text-ink1">{a.display_name}</span>
                          {a.school_tag && (
                            <span className="truncate text-[10px] text-ink2">{a.school_tag}</span>
                          )}
                        </div>
                        <span
                          className={`shrink-0 rounded border px-1.5 py-0.5 text-[9.5px] font-bold ${reliabilityStyle(
                            sc?.reliability_tag || "样本积累中"
                          )}`}
                        >
                          {sc?.reliability_tag || "样本积累中"}
                        </span>
                      </div>

                      <div className="font-mono-num mt-1.5 flex items-center justify-between text-[10.5px] text-ink2">
                        <span>
                          30日胜率{" "}
                          <b className="text-ink1">
                            {sc && sc.verified_calls > 0 ? `${sc.t1_win_rate.toFixed(0)}%` : "--"}
                          </b>
                        </span>
                        <span>
                          次日均益{" "}
                          <b
                            className={
                              (sc?.t1_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"
                            }
                          >
                            {sc && sc.verified_calls > 0 ? fmtPct(sc.t1_avg_pct) : "--"}
                          </b>
                        </span>
                        <span>
                          点评{" "}
                          <b className="text-ink1">
                            {a.review_count ?? sc?.total_calls ?? 0} 条
                          </b>
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* Right: Author profile & recent calls */}
          <div className="panel-card flex min-h-0 flex-col gap-3 overflow-hidden p-3 lg:col-span-7">
            {!activeAuthor ? (
              <div className="py-12 text-center text-ink2">请在左侧选择一位知名选手查看档案与历史言论</div>
            ) : (
              <>
                <div className="space-y-1.5 border-b border-hairline pb-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Award className="h-4 w-4 text-gold" />
                      <span className="text-sm font-bold text-ink1">{activeAuthor.display_name}</span>
                      <span className="rounded border border-gold/40 bg-gold/15 px-1.5 py-0.5 text-[10px] font-bold text-gold">
                        {activeAuthor.tier}级 · {activeAuthor.school_tag || "短线派"}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <FollowToggleButton
                        targetType="KOL"
                        targetKey={activeAuthor.author_id}
                        targetName={activeAuthor.display_name}
                        size="xs"
                        followedLabel="已关注选手"
                        unfollowedLabel="关注选手"
                      />
                      <span
                        className={`rounded border px-2 py-0.5 text-[10.5px] font-bold ${reliabilityStyle(
                          activeScorecard?.reliability_tag || "样本积累中"
                        )}`}
                      >
                        {activeScorecard?.reliability_tag || "样本积累中"}
                      </span>
                    </div>
                  </div>
                  <p className="text-[11px] leading-relaxed text-ink2">
                    {activeAuthor.bio || "长期跟踪的高辨识度实战选手。"}
                  </p>
                  <div className="font-mono-num grid grid-cols-2 gap-2 pt-1 sm:grid-cols-4">
                    <div className="rounded bg-subtle px-2.5 py-1.5">
                      <div className="text-[10px] text-ink2">30日验真出手</div>
                      <div className="font-bold text-ink1">{activeScorecard?.verified_calls ?? 0} 次</div>
                    </div>
                    <div className="rounded bg-subtle px-2.5 py-1.5">
                      <div className="text-[10px] text-ink2">次日胜率</div>
                      <div className="font-bold text-ink1">
                        {activeScorecard && activeScorecard.verified_calls > 0
                          ? `${activeScorecard.t1_win_rate.toFixed(1)}%`
                          : "--"}
                      </div>
                    </div>
                    <div className="rounded bg-subtle px-2.5 py-1.5">
                      <div className="text-[10px] text-ink2">次日均益</div>
                      <div
                        className={`font-bold ${
                          (activeScorecard?.t1_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"
                        }`}
                      >
                        {activeScorecard && activeScorecard.verified_calls > 0
                          ? fmtPct(activeScorecard.t1_avg_pct)
                          : "--"}
                      </div>
                    </div>
                    <div className="rounded bg-subtle px-2.5 py-1.5">
                      <div className="text-[10px] text-ink2">大面率（≤-4%）</div>
                      <div className="font-bold text-purpleWarn">
                        {activeScorecard && activeScorecard.verified_calls > 0
                          ? `${activeScorecard.noodle_rate.toFixed(1)}%`
                          : "--"}
                      </div>
                    </div>
                  </div>
                </div>

                <div className="flex items-center justify-between">
                  <span className="font-semibold text-ink1">近期公开提及标的与盘后验真</span>
                  <span className="font-mono-num text-[10px] text-ink2">
                    {detail?.recent_reviews.length ?? 0} 条记录
                  </span>
                </div>

                {loadingDetail ? (
                  <div className="py-8 text-center text-ink2">正在加载近期发言记录...</div>
                ) : !detail || detail.recent_reviews.length === 0 ? (
                  <div className="rounded border border-hairline/70 bg-subtle/40 py-8 text-center text-ink2">
                    暂未收录该选手近期公开个股发言（盘中/盘后定时采集或私域摘录入库后将自动归档于此）
                  </div>
                ) : (
                  <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
                    {detail.recent_reviews.map((rev: KolReviewItem) => {
                      const sb = stanceBadge(rev.stance);
                      const extUrl = safeHttpUrl(rev.source_url);
                      return (
                        <div
                          key={rev.review_id}
                          className="space-y-1 rounded border border-hairline/80 bg-subtle/45 p-2.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-1.5">
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() =>
                                  inspectStock(rev.symbol, {
                                    title: `${activeAuthor.display_name} 近期点评标的`,
                                    items: (detail?.recent_reviews ?? []).map((item) => ({
                                      symbol: item.symbol,
                                      name: item.stock_name || item.symbol,
                                    })),
                                  })
                                }
                                title="点击原地查看个股K线与情报详情"
                                className="font-bold text-optic hover:underline"
                              >
                                {rev.stock_name || rev.symbol}
                              </button>
                              <span className="font-mono-num text-[10px] text-ink2">{rev.symbol}</span>
                              <span className={`rounded border px-1.5 py-0.5 text-[9.5px] font-bold ${sb.cls}`}>
                                {sb.label}
                              </span>
                            </div>
                            <div className="font-mono-num flex items-center gap-2 text-[10px]">
                              {rev.t1_close_pct !== null && (
                                <span className={rev.t1_close_pct >= 0 ? "text-up" : "text-down"}>
                                  次日 {fmtPct(rev.t1_close_pct)}
                                </span>
                              )}
                              {rev.t3_close_pct !== null && (
                                <span className={rev.t3_close_pct >= 0 ? "text-up" : "text-down"}>
                                  3日 {fmtPct(rev.t3_close_pct)}
                                </span>
                              )}
                            </div>
                          </div>
                          <p className="leading-relaxed text-ink1">{rev.summary_text}</p>
                          <div className="flex items-center justify-between gap-2 text-[10px] text-ink2">
                            <span className="font-mono-num">
                              {rev.source_platform} · {rev.published_at || rev.trade_date}
                              {rev.crosscheck_grade ? ` · ${rev.crosscheck_grade}` : ""}
                            </span>
                            {extUrl && (
                              <a
                                href={extUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-0.5 text-optic hover:underline"
                              >
                                查看原帖
                                <ExternalLink className="h-2.5 w-2.5" />
                              </a>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            )}
          </div>
        </div>
          )}
        </div>
      )}
      </div>
    </div>
  );
}
