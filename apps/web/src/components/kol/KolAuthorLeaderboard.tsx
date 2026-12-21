"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Award, ExternalLink, Search } from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { kolApi } from "@/lib/kolApi";
import { fmtPct } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore } from "@/stores/useTerminalStore";
import type { KolReviewItem } from "@/types/terminal";
import { reliabilityStyle, safeHttpUrl, stanceBadge } from "./kolPresentation";

type SortMode = "win_rate" | "avg_pct" | "calls";
type ReliabilityFilter = "ALL" | "实盘强手" | "稳健观察" | "反向明灯";

export function KolAuthorLeaderboard({ initialId, inspectStock }: {
  initialId: string;
  inspectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
}) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.accessToken ? s.authUser?.user_id ?? null : null);
  const [selected, setSelectedId] = useState(initialId);
  const { data, isLoading: loading, isError } = useQuery({
    queryKey: ["intel", "kol", owner, "authors"],
    queryFn: () => kolApi.listAuthors(true, accessToken, true),
    staleTime: 30_000,
    retry: false,
  });
  const [reliabilityFilter, setReliabilityFilter] = useState<ReliabilityFilter>("ALL");
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState<SortMode>("win_rate");
  const activeLeaderboardAuthors = useMemo(
    () =>
      (data?.authors ?? []).filter(
        (a) =>
          (a.review_count ?? 0) > 0 ||
          (a.scorecard?.total_calls ?? 0) > 0 ||
          (a.scorecard?.verified_calls ?? 0) > 0
      ),
    [data]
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

  const current = filteredAuthors.find((a) => a.author_id === selected) ?? filteredAuthors[0];
  const selectedId = current?.author_id ?? "";
  const { data: detail, isLoading: loadingDetail, isError: detailError } = useQuery({
    queryKey: ["intel", "kol", owner, "author", selectedId],
    queryFn: () => kolApi.getAuthorDetail(selectedId, accessToken),
    enabled: !!selectedId,
    staleTime: 30_000,
    retry: false,
  });
  const activeAuthor = detail?.author ?? current;
  const activeScorecard = detail?.scorecard ?? activeAuthor?.scorecard;
  return (
    <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-12">
      {/* Left: Author leaderboard list */}
      <div className="panel-card flex min-h-0 flex-col gap-2 p-3 lg:col-span-5">
        <div className="flex flex-wrap items-center gap-1.5">
          {(["ALL", "实盘强手", "稳健观察", "反向明灯"] as const).map((rf) => (
            <button
              key={rf}
              type="button"
              onClick={() => setReliabilityFilter(rf)}
              className={`rounded-subtle border px-2 py-0.5 text-[11px] font-semibold ${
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
              className="w-full rounded-subtle border border-hairline bg-subtle py-1 pl-7 pr-2 text-[11px] text-ink1 outline-none focus:border-optic"
            />
          </div>
          <PrecisionSelect<SortMode>
            aria-label="博主胜率榜排序" value={sortBy} onChange={setSortBy}
            options={[["win_rate", "按30日胜率"], ["avg_pct", "按次日均益"], ["calls", "按验真次数"]]}
          />
        </div>

        {loading ? (
          <div className="py-10 text-center text-ink2">正在汇总近期验真胜率…</div>
        ) : filteredAuthors.length === 0 ? (
          <div className="py-10 text-center text-ink2">{isError ? "无法读取博主榜，请刷新重试" : "未找到符合条件的跟踪选手"}</div>
        ) : (
          <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-1 max-lg:max-h-[40dvh]">
            {filteredAuthors.map((a) => {
              const sc = a.scorecard;
              const active = a.author_id === selectedId;
              return (
                <button
                  key={a.author_id}
                  type="button"
                  onClick={() => setSelectedId(a.author_id)}
                  className={`w-full rounded-subtle border p-2.5 text-left transition-colors ${
                    active
                      ? "border-optic/60 bg-optic/10"
                      : "border-hairline/80 bg-subtle/50 hover:border-hairline hover:bg-subtle"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span
                        className={`rounded-subtle border px-1 py-0.5 text-[11px] font-bold ${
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
                      className={`shrink-0 rounded-subtle border px-1.5 py-0.5 text-[11px] font-bold ${reliabilityStyle(
                        sc?.reliability_tag || "样本积累中"
                      )}`}
                    >
                      {sc?.reliability_tag || "样本积累中"}
                    </span>
                  </div>

                  <div className="font-mono-num mt-1.5 flex items-center justify-between text-[11px] text-ink2">
                    <span>
                      30日胜率{" "}
                      <b className="text-ink1">
                        {sc && sc.verified_calls > 0 ? fmtPct(sc.t1_win_rate, 0, false) : "--"}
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
      <div className="panel-card flex min-h-0 flex-col gap-3 overflow-y-auto p-3 lg:col-span-7">
        {!activeAuthor ? (
          <div className="py-12 text-center text-ink2">选择实盘博主，查看档案与近期点评</div>
        ) : (
          <>
            <div className="space-y-1.5 border-b border-hairline pb-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Award className="h-4 w-4 text-gold" />
                  <span className="text-sm font-bold text-ink1">{activeAuthor.display_name}</span>
                  <span className="rounded-subtle border border-gold/40 bg-gold/15 px-1.5 py-0.5 text-[10px] font-bold text-gold">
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
                    className={`rounded-subtle border px-2 py-0.5 text-[11px] font-bold ${reliabilityStyle(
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
                <div className="rounded-subtle bg-subtle px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">30日验真出手</div>
                  <div className="font-bold text-ink1">{activeScorecard?.verified_calls ?? 0} 次</div>
                </div>
                <div className="rounded-subtle bg-subtle px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">次日胜率</div>
                  <div className="font-bold text-ink1">
                    {activeScorecard && activeScorecard.verified_calls > 0
                      ? fmtPct(activeScorecard.t1_win_rate, 1, false)
                      : "--"}
                  </div>
                </div>
                <div className="rounded-subtle bg-subtle px-2.5 py-1.5">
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
                <div className="rounded-subtle bg-subtle px-2.5 py-1.5">
                  <div className="text-[10px] text-ink2">大面率（≤-4%）</div>
                  <div className="font-bold text-purpleWarn">
                    {activeScorecard && activeScorecard.verified_calls > 0
                      ? fmtPct(activeScorecard.noodle_rate, 1, false)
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
              <div className="rounded-subtle border border-hairline/70 bg-subtle/40 py-8 text-center text-ink2">
                {detailError ? "选手点评暂时无法读取" : "暂未收录该选手近期公开点评"}
              </div>
            ) : (
              <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
                {detail.recent_reviews.map((rev: KolReviewItem) => {
                  const sb = stanceBadge(rev.stance);
                  const extUrl = safeHttpUrl(rev.source_url);
                  return (
                    <div
                      key={rev.review_id}
                      className="space-y-1 rounded-subtle border border-hairline/80 bg-subtle/45 p-2.5"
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
                            title="个股走势与情报"
                            className="font-bold text-optic hover:underline"
                          >
                            {rev.stock_name || rev.symbol}
                          </button>
                          <span className="font-mono-num text-[10px] text-ink2">{rev.symbol}</span>
                          <span className={`rounded-subtle border px-1.5 py-0.5 text-[11px] font-bold ${sb.cls}`}>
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
  );
}
