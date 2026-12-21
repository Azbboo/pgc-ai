"use client";

import { InfoTip } from "@/components/shared/InfoTip";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, ShieldCheck, Sparkles, Tag } from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { reviewApi } from "@/lib/reviewApi";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { SeatLeaderboardDetail } from "./SeatLeaderboardDetail";
import { SeatAliasAdminModal } from "./SeatAliasAdminModal";

type SubView = "leaderboard" | "emerging";

export function SeatLeaderboardPanel({
  onSelectStock,
  onInspectStock,
}: {
  onSelectStock: (symbol: string) => void;
  onInspectStock?: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
}) {
  const authUser = useAuthStore((s) => s.authUser);
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const inspectStock = onInspectStock ?? openQuickView;
  const isAdmin = authUser?.role === "admin";

  const [subView, setSubView] = useState<SubView>("leaderboard");
  const [days, setDays] = useState<10 | 30 | 60>(30);
  const [groupBy, setGroupBy] = useState<"trader" | "branch">("trader");
  const [verifiedOnly, setVerifiedOnly] = useState(true);
  const [sortBy, setSortBy] = useState("win_rate");
  const [search, setSearch] = useState("");

  const [selected, setSelectedKey] = useState("");
  const [aliasOpen, setAliasOpen] = useState(false);
  const [prefillPattern, setPrefillPattern] = useState("");
  const client = useQueryClient();
  const board = useQuery({
    queryKey: ["review", "seats", days, groupBy, verifiedOnly, sortBy, search],
    queryFn: () => reviewApi.seatLeaderboard({ days, groupBy, verifiedOnly, sortBy, search, limit: 60 }),
    enabled: subView === "leaderboard",
    staleTime: 30_000,
    retry: false,
  });
  const newcomers = useQuery({
    queryKey: ["review", "emerging", days],
    queryFn: () => reviewApi.emergingSeats(days, 30),
    enabled: subView === "emerging",
    staleTime: 30_000,
    retry: false,
  });
  const items = board.data?.items ?? [];
  const emerging = newcomers.data?.items ?? [];
  const selectedKey = items.find((item) => item.key === selected)?.key ?? items[0]?.key ?? "";
  const active = subView === "leaderboard" ? board : newcomers;
  const loading = active.isLoading;

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2 text-xs lg:overflow-hidden">
      {/* Toolbar */}
      <div className="panel-card flex flex-wrap items-center justify-between gap-2 px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" aria-pressed={subView === "emerging"} className="desk-button"
            onClick={() => setSubView(subView === "emerging" ? "leaderboard" : "emerging")}>
            <Sparkles size={13} />
            {subView === "emerging" ? "返回胜率排名" : "查看新晋席位"}
          </button>
          {subView === "emerging" && (
            <InfoTip label="新晋席位口径" content={`近 ${days} 日龙虎榜中买额靠前、尚未归属具体游资的活跃营业部。`} />
          )}
          <span className="font-mono-num text-[11px] text-ink2">
            最新样本 {active.data ? active.data.actual_days + " 日" : "—"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center rounded-subtle border border-hairline bg-subtle p-0.5 text-[11px]">
            {([10, 30, 60] as const).map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDays(d)}
                className={`font-mono-num rounded-subtle px-2 py-0.5 font-semibold ${
                  days === d ? "bg-panel text-optic" : "text-ink2 hover:text-ink1"
                }`}
              >
                {d}日
              </button>
            ))}
          </div>

          {subView === "leaderboard" && (
            <>
              <div className="flex items-center rounded-subtle border border-hairline bg-subtle p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setGroupBy("trader")}
                  className={`font-mono-num rounded-subtle px-2 py-0.5 font-semibold ${
                    groupBy === "trader" ? "bg-panel text-gold" : "text-ink2 hover:text-ink1"
                  }`}
                >
                  游资归并
                </button>
                <button
                  type="button"
                  onClick={() => setGroupBy("branch")}
                  className={`font-mono-num rounded-subtle px-2 py-0.5 font-semibold ${
                    groupBy === "branch" ? "bg-panel text-gold" : "text-ink2 hover:text-ink1"
                  }`}
                >
                  单营业部
                </button>
              </div>
              <label className="flex cursor-pointer items-center gap-1 rounded-subtle border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1">
                <input
                  type="checkbox"
                  checked={verifiedOnly}
                  onChange={(e) => setVerifiedOnly(e.target.checked)}
                  className="accent-optic"
                />
                仅真席
              </label>
            </>
          )}

          <button
            type="button"
            onClick={() => {
              setPrefillPattern("");
              setAliasOpen(true);
            }}
            className="inline-flex items-center gap-1 rounded-subtle border border-hairline bg-subtle px-2 py-1 text-[11px] font-semibold text-ink1 hover:border-optic"
          >
            <ShieldCheck className="h-3 w-3 text-gold" />
            {isAdmin ? "席位打标管理" : "查看席位词典"}
          </button>
        </div>
      </div>

      {/* Main Content */}
      {active.isError ? (
        <button className="desk-button" onClick={() => void active.refetch()}>席位数据暂时无法读取，点击重试</button>
      ) : subView === "emerging" ? (
        <div className="panel-card min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
          {emerging.length === 0 ? (
            <div className="py-12 text-center text-ink2">{loading ? "正在查找新晋席位…" : "近期暂无未打标活跃席位"}</div>
          ) : (
            <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
              {emerging.map((em) => (
                <div
                  key={em.seat_name}
                  className="flex items-center justify-between gap-2 rounded-subtle border border-hairline/80 bg-subtle/40 p-3"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => openSeatDossier(em.seat_name)}
                        className="truncate font-bold text-optic hover:underline"
                      >
                        {em.seat_name}
                      </button>
                      <span className="font-mono-num rounded-subtle bg-subtle px-1.5 py-0.5 text-[11px] text-ink2">
                        {em.appearances}次 · {em.latest_trade_date}
                      </span>
                    </div>
                    <div className="font-mono-num flex flex-wrap items-center gap-3 text-[11px] text-ink2">
                      <span>
                        总买 <b className="text-up">{fmtPrice(em.total_buy_yi)}亿</b>
                      </span>
                      <span>
                        次日胜率{" "}
                        <b className="text-ink1">
                          {em.t1_win_rate !== null ? fmtPct(em.t1_win_rate, 0, false) : "待验证"}
                        </b>
                      </span>
                      <span>
                        次日均收{" "}
                        <b className={(em.t1_close_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"}>
                          {em.t1_close_avg_pct !== null ? fmtPct(em.t1_close_avg_pct) : "--"}
                        </b>
                      </span>
                    </div>
                    {em.top_stocks.length > 0 && (
                      <div className="truncate text-[10px] text-ink2">
                        近期介入：{em.top_stocks.join("、")}
                      </div>
                    )}
                  </div>

                  <div className="flex shrink-0 flex-col items-end gap-1">
                    <FollowToggleButton
                      targetType="SEAT"
                      targetKey={em.seat_name}
                      targetName={em.seat_name}
                      size="xs"
                    />
                    {isAdmin && (
                      <button
                        type="button"
                        onClick={() => {
                          setPrefillPattern(em.normalized_pattern);
                          setAliasOpen(true);
                        }}
                        className="inline-flex shrink-0 items-center gap-1 rounded-subtle border border-gold/45 bg-gold/15 px-2 py-1 text-[11px] font-bold text-gold hover:bg-gold/25"
                      >
                        <Tag className="h-3 w-3" />
                        打标纳管
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-2 overflow-hidden lg:grid-cols-12">
          {/* Left: Ranked seats */}
          <div className="panel-card flex min-h-0 flex-col gap-2 p-3 lg:col-span-5">
            <div className="flex items-center gap-2">
              <div className="relative min-w-0 flex-1">
                <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-ink2" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="搜游资或营业部（如 彩田路）"
                  className="w-full rounded-subtle border border-hairline bg-subtle py-1 pl-7 pr-2 text-[11px] text-ink1 outline-none focus:border-optic"
                />
              </div>
              <PrecisionSelect aria-label="席位胜率榜排序" value={sortBy} onChange={setSortBy}
                options={[["win_rate", "按次日胜率"], ["avg_pct", "按次日均益"], ["buy_yi", "按买入总额"], ["appearances", "按上榜次数"]]} />
            </div>

            {loading ? (
              <div className="py-10 text-center text-ink2">正在统计近 {days} 日龙虎榜胜率与盈亏...</div>
            ) : items.length === 0 ? (
              <div className="py-10 text-center text-ink2">当前筛选条件下暂无符合席位记录</div>
            ) : (
              <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-1 max-lg:max-h-[40dvh]">
                {items.map((it) => {
                  const active = it.key === selectedKey;
                  return (
                    <button
                      key={it.key}
                      type="button"
                      onClick={() => setSelectedKey(it.key)}
                      className={`w-full rounded-subtle border p-2 text-left transition-colors ${
                        active
                          ? "border-optic/60 bg-optic/10"
                          : "border-hairline/80 bg-subtle/40 hover:bg-subtle"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          <span className="rounded-subtle border border-gold/40 bg-gold/15 px-1 py-0.5 text-[11px] font-bold text-gold">
                            {it.tier}级
                          </span>
                          <span className="truncate font-bold text-ink1">{it.display_name}</span>
                          {it.branches.length > 1 && (
                            <span className="font-mono-num rounded-subtle bg-subtle px-1 text-[11px] text-ink2">
                              {it.branches.length}席
                            </span>
                          )}
                        </div>
                        <span className="font-mono-num shrink-0 text-[10px] font-bold text-up">
                          买 {fmtPrice(it.total_buy_yi)}亿
                        </span>
                      </div>
                      <div className="font-mono-num mt-1 flex items-center justify-between text-[10px] text-ink2">
                        <span>
                          次日胜率{" "}
                          <b className="text-ink1">
                            {it.t1_win_rate !== null ? fmtPct(it.t1_win_rate, 0, false) : "待验"}
                          </b>
                        </span>
                        <span>
                          次日{" "}
                          <b className={(it.t1_close_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"}>
                            {it.t1_close_avg_pct !== null ? fmtPct(it.t1_close_avg_pct) : "--"}
                          </b>
                        </span>
                        <span>
                          三日{" "}
                          <b className={(it.t3_close_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"}>
                            {it.t3_close_avg_pct !== null ? fmtPct(it.t3_close_avg_pct) : "--"}
                          </b>
                        </span>
                        <span>{it.appearances}次</span>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <SeatLeaderboardDetail selectedKey={selectedKey} days={days} verifiedOnly={verifiedOnly}
            inspectStock={inspectStock} onSelectStock={onSelectStock} />
        </div>
      )}

      <SeatAliasAdminModal
        open={aliasOpen}
        prefillPattern={prefillPattern}
        onOpenChange={setAliasOpen}
        onChanged={() => {
          for (const key of ["seats", "emerging", "seat"]) {
            void client.invalidateQueries({ queryKey: ["review", key] });
          }
        }}
      />
    </div>
  );
}
