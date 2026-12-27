"use client";

import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { kolApi } from "@/lib/kolApi";
import { fmtPct } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore } from "@/stores/useTerminalStore";
import type { KolAuthorItem } from "@/types/terminal";
import { reliabilityStyle } from "./kolPresentation";
import { KolAuthorDetailPane } from "./KolAuthorDetailPane";
import { KolWorkbar, type KolNav } from "./KolWorkbar";

type SortMode = "win_rate" | "avg_pct" | "t3_avg_pct" | "calls";
type ReliabilityFilter = "ALL" | "实盘强手" | "稳健观察" | "反向明灯";

const MIN_VERIFIED_CALLS = 5;

function matchAuthorQuery(author: KolAuthorItem, needle: string): boolean {
  const clean = needle.trim().toLowerCase();
  if (!clean) return false;
  return (
    author.author_id.toLowerCase() === clean ||
    author.display_name.trim().toLowerCase() === clean
  );
}

export function KolAuthorLeaderboard({
  subMode = "leaderboard",
  onChangeSub,
  initialId,
  contextSymbol,
  inspectStock,
  onAskStock,
  onClearAuthorParam,
}: Partial<KolNav> & {
  initialId: string;
  contextSymbol?: string;
  inspectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onAskStock?: (symbol: string, name: string, review: string) => void;
  onClearAuthorParam?: () => void;
}) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => (s.accessToken ? s.authUser?.user_id ?? null : null));
  const [selected, setSelectedId] = useState(initialId);
  const [reliabilityFilter, setReliabilityFilter] = useState<ReliabilityFilter>("ALL");
  const [minVerifiedOnly, setMinVerifiedOnly] = useState(true);
  const [search, setSearch] = useState("");
  const [sortBy, setSortBy] = useState<SortMode>("win_rate");

  const { data, isLoading: loading, isError } = useQuery({
    queryKey: ["intel", "kol", owner, "authors"],
    queryFn: () => kolApi.listAuthors(true, accessToken, true),
    staleTime: 30_000,
    retry: false,
  });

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

  const deepLinkedAuthor = useMemo(
    () => (initialId ? activeLeaderboardAuthors.find((a) => matchAuthorQuery(a, initialId)) ?? null : null),
    [activeLeaderboardAuthors, initialId]
  );

  useEffect(() => {
    if (deepLinkedAuthor) {
      setSelectedId(deepLinkedAuthor.author_id);
      if ((deepLinkedAuthor.scorecard?.verified_calls ?? 0) < MIN_VERIFIED_CALLS) {
        setMinVerifiedOnly(false);
      }
    } else if (initialId) {
      setSelectedId(initialId);
    }
  }, [deepLinkedAuthor, initialId]);

  const filteredAuthors = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = activeLeaderboardAuthors.filter((a) => {
      const isDeepTarget = Boolean(initialId && matchAuthorQuery(a, initialId));
      const tag = a.scorecard?.reliability_tag || "样本积累中";
      if (!isDeepTarget && minVerifiedOnly && (a.scorecard?.verified_calls ?? 0) < MIN_VERIFIED_CALLS) {
        return false;
      }
      if (!isDeepTarget && reliabilityFilter !== "ALL" && tag !== reliabilityFilter) return false;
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
      } else if (sortBy === "t3_avg_pct") {
        const t3Diff = (sb?.t3_avg_pct ?? -999) - (sa?.t3_avg_pct ?? -999);
        if (t3Diff !== 0) return t3Diff;
      } else if (sortBy === "calls") {
        const callDiff = (sb?.verified_calls ?? 0) - (sa?.verified_calls ?? 0);
        if (callDiff !== 0) return callDiff;
      } else {
        const winDiff = (sb?.t1_win_rate ?? -1) - (sa?.t1_win_rate ?? -1);
        if (winDiff !== 0) return winDiff;
      }
      const totalDiff =
        (b.review_count ?? sb?.total_calls ?? 0) - (a.review_count ?? sa?.total_calls ?? 0);
      if (totalDiff !== 0) return totalDiff;
      return (a.tier === "S" ? 1 : a.tier === "A" ? 2 : 3) - (b.tier === "S" ? 1 : b.tier === "A" ? 2 : 3);
    });
    return list;
  }, [activeLeaderboardAuthors, initialId, minVerifiedOnly, reliabilityFilter, search, sortBy]);

  const current =
    filteredAuthors.find((a) => a.author_id === selected || matchAuthorQuery(a, selected)) ??
    filteredAuthors[0];
  const selectedId = current?.author_id ?? "";
  const { data: detail, isLoading: loadingDetail, isError: detailError } = useQuery({
    queryKey: ["intel", "kol", owner, "author", selectedId],
    queryFn: () => kolApi.getAuthorDetail(selectedId, accessToken),
    enabled: !!selectedId,
    staleTime: 30_000,
    retry: false,
  });
  const activeAuthor = detail?.author ?? current;

  const reliabilityButtons = (
    <div className="flex flex-wrap items-center gap-1">
      {(["ALL", "实盘强手", "稳健观察", "反向明灯"] as const).map((rf) => (
        <button
          key={rf}
          type="button"
          aria-pressed={reliabilityFilter === rf}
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
    </div>
  );

  const minVerifiedToggle = (
    <label className="inline-flex cursor-pointer items-center gap-1 rounded-subtle border border-hairline bg-subtle px-2 py-0.5 text-[11px] text-ink1">
      <input
        type="checkbox"
        checked={minVerifiedOnly}
        onChange={(e) => setMinVerifiedOnly(e.target.checked)}
        className="accent-optic"
      />
      仅看验真 ≥ 5 次
    </label>
  );

  const searchInput = (
    <div className="relative w-full lg:w-40">
      <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-ink2" />
      <input
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="搜选手或流派..."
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

  const sortSelect = (
    <PrecisionSelect<SortMode>
      aria-label="博主胜率榜排序"
      value={sortBy}
      onChange={setSortBy}
      options={[
        ["win_rate", "按30日胜率"],
        ["avg_pct", "按次日均益"],
        ["t3_avg_pct", "按3日均益"],
        ["calls", "按验真次数"],
      ]}
    />
  );

  const activeFilterCount =
    (reliabilityFilter !== "ALL" ? 1 : 0) + (!minVerifiedOnly ? 1 : 0) + (search.trim() ? 1 : 0);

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
                {reliabilityButtons}
                {minVerifiedToggle}
                {initialId && (
                  <button
                    type="button"
                    onClick={() => onClearAuthorParam?.()}
                    className="inline-flex items-center gap-1 rounded-subtle border border-optic/50 bg-optic/15 px-2 py-0.5 text-[11px] font-semibold text-optic"
                  >
                    定位：{deepLinkedAuthor?.display_name || initialId}
                    <X className="h-3 w-3" />
                  </button>
                )}
              </div>
              <div className="flex items-center gap-1.5">
                {searchInput}
                {sortSelect}
              </div>
            </>
          }
          mobileFilterPanel={
            <div className="space-y-2.5 text-[11px]">
              <div className="space-y-1">
                <span className="font-semibold text-ink2">可信标签</span>
                {reliabilityButtons}
              </div>
              <div className="flex items-center justify-between gap-2">
                {minVerifiedToggle}
                {sortSelect}
              </div>
              {searchInput}
            </div>
          }
        />
      )}

      <div className="grid min-h-0 flex-1 grid-cols-1 gap-2.5 p-2.5 lg:grid-cols-12 lg:overflow-hidden">
        {/* Left: Author leaderboard list */}
        <div className="panel-card flex min-h-0 flex-col gap-2 p-3 lg:col-span-5">
          {contextSymbol && (
            <div className="flex items-center justify-between rounded-subtle border border-optic/30 bg-optic/5 px-2 py-1 text-[11px] text-ink2">
              <span>
                来自个股 <b className="font-mono-num text-optic">{contextSymbol}</b> 的实盘博主档案
              </span>
              <button
                type="button"
                onClick={() => inspectStock(contextSymbol)}
                className="font-semibold text-optic hover:underline"
              >
                看个股
              </button>
            </div>
          )}

          {loading ? (
            <div className="py-10 text-center text-ink2">正在汇总近期验真胜率…</div>
          ) : filteredAuthors.length === 0 ? (
            <div className="space-y-2 py-10 text-center text-ink2">
              <div>{isError ? "无法读取博主榜，请刷新重试" : "未找到符合条件的跟踪选手"}</div>
              {minVerifiedOnly && activeLeaderboardAuthors.length > 0 && (
                <button
                  type="button"
                  onClick={() => setMinVerifiedOnly(false)}
                  className="rounded-subtle border border-optic/50 bg-optic/10 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic/20"
                >
                  取消「验真 ≥ 5 次」查看全部 {activeLeaderboardAuthors.length} 位选手
                </button>
              )}
            </div>
          ) : (
            <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-1 max-lg:max-h-[40dvh]">
              {filteredAuthors.map((a) => {
                const sc = a.scorecard;
                const active = a.author_id === selectedId;
                return (
                  <div
                    key={a.author_id}
                    className={`rounded-subtle border p-2.5 transition-colors ${
                      active
                        ? "border-optic/60 bg-optic/10"
                        : "border-hairline/80 bg-subtle/50 hover:border-hairline hover:bg-subtle"
                    }`}
                  >
                    <button
                      type="button"
                      aria-pressed={active}
                      onClick={() => setSelectedId(a.author_id)}
                      className="w-full text-left"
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

                      <div className="font-mono-num mt-1.5 flex flex-wrap items-center justify-between gap-1 text-[11px] text-ink2">
                        <span>
                          胜率{" "}
                          <b className="text-ink1">
                            {sc && sc.verified_calls > 0 ? fmtPct(sc.t1_win_rate, 0, false) : "--"}
                          </b>
                        </span>
                        <span>
                          次日{" "}
                          <b className={(sc?.t1_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"}>
                            {sc && sc.verified_calls > 0 ? fmtPct(sc.t1_avg_pct) : "--"}
                          </b>
                        </span>
                        <span>
                          3日{" "}
                          <b className={(sc?.t3_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"}>
                            {sc && sc.verified_calls > 0 && sc.t3_avg_pct != null
                              ? fmtPct(sc.t3_avg_pct)
                              : "--"}
                          </b>
                        </span>
                        <span>
                          验真 <b className="text-ink1">{sc?.verified_calls ?? 0}</b> 次
                        </span>
                      </div>
                    </button>
                    {active && (
                      <div className="mt-1.5 flex justify-end lg:hidden">
                        <FollowToggleButton
                          targetType="KOL"
                          targetKey={a.author_id}
                          targetName={a.display_name}
                          size="xs"
                        />
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <KolAuthorDetailPane
          activeAuthor={activeAuthor}
          detail={detail}
          loadingDetail={loadingDetail}
          detailError={detailError}
          inspectStock={inspectStock}
          onAskStock={onAskStock}
        />
      </div>
    </div>
  );
}
