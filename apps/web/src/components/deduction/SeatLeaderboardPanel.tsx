"use client";

import { useCallback, useEffect, useState } from "react";
import { Award, LineChart, Search, ShieldCheck, Sparkles, Tag } from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import { fmtPct } from "@/lib/formatters";
import { reviewApi } from "@/lib/reviewApi";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  EmergingSeatItem,
  SeatDossierPayload,
  SeatLeaderboardItem,
} from "@/types/terminal";
import { SeatAliasAdminModal } from "./SeatAliasAdminModal";

type SubView = "leaderboard" | "emerging";

function fmtWan(wan: number): string {
  const abs = Math.abs(wan);
  const sign = wan > 0 ? "+" : wan < 0 ? "-" : "";
  if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(2)}亿`;
  return `${sign}${Math.round(abs)}万`;
}

export function SeatLeaderboardPanel({
  onSelectStock,
  onInspectStock,
  embedded = false,
}: {
  onSelectStock: (symbol: string) => void;
  onInspectStock?: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  embedded?: boolean;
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

  const [actualDays, setActualDays] = useState(0);
  const [items, setItems] = useState<SeatLeaderboardItem[]>([]);
  const [emerging, setEmerging] = useState<EmergingSeatItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [selectedKey, setSelectedKey] = useState("");
  const [detail, setDetail] = useState<SeatDossierPayload | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [aliasOpen, setAliasOpen] = useState(false);
  const [prefillPattern, setPrefillPattern] = useState("");

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [lb, em] = await Promise.all([
        reviewApi.seatLeaderboard({ days, groupBy, verifiedOnly, sortBy, search, limit: 60 }),
        reviewApi.emergingSeats(days, 30),
      ]);
      setItems(lb.items || []);
      setActualDays(lb.actual_days || em.actual_days || 0);
      setEmerging(em.items || []);
      setSelectedKey((prev) => {
        if (prev && (lb.items || []).some((x) => x.key === prev)) return prev;
        return lb.items?.[0]?.key || "";
      });
    } catch {
      // keep safe state
    } finally {
      setLoading(false);
    }
  }, [days, groupBy, verifiedOnly, sortBy, search]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (!selectedKey || subView !== "leaderboard") {
      setDetail(null);
      return;
    }
    let alive = true;
    setLoadingDetail(true);
    reviewApi
      .seatDossier(selectedKey, undefined, days, verifiedOnly)
      .then((res) => {
        if (alive) setDetail(res);
      })
      .catch(() => {
        if (alive) setDetail(null);
      })
      .finally(() => {
        if (alive) setLoadingDetail(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedKey, days, verifiedOnly, subView]);

  return (
    <div
      className={
        embedded
          ? "flex min-h-0 flex-1 flex-col gap-2.5 overflow-hidden text-xs"
          : "flex min-h-0 flex-1 flex-col gap-2.5 overflow-hidden bg-app p-3 text-xs"
      }
    >
      {/* Toolbar */}
      <div className="panel-card flex flex-wrap items-center justify-between gap-2 px-3 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setSubView("leaderboard")}
            className={`inline-flex items-center gap-1 rounded border px-2.5 py-1 text-[11px] font-bold ${
              subView === "leaderboard"
                ? "border-gold/50 bg-gold/15 text-gold"
                : "border-hairline bg-subtle text-ink2 hover:text-ink1"
            }`}
          >
            <Award className="h-3.5 w-3.5" />
            席位胜率榜 ({items.length})
          </button>
          <button
            type="button"
            onClick={() => setSubView("emerging")}
            className={`inline-flex items-center gap-1 rounded border px-2.5 py-1 text-[11px] font-bold ${
              subView === "emerging"
                ? "border-up/50 bg-up/15 text-up"
                : "border-hairline bg-subtle text-ink2 hover:text-ink1"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" />
            新晋未标猛席 ({emerging.length})
          </button>
          <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
            实盘样本 {actualDays} 日
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <div className="flex items-center rounded border border-hairline bg-subtle p-0.5 text-[10.5px]">
            {([10, 30, 60] as const).map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDays(d)}
                className={`rounded px-2 py-0.5 font-semibold ${
                  days === d ? "bg-panel text-optic" : "text-ink2 hover:text-ink1"
                }`}
              >
                {d}日
              </button>
            ))}
          </div>

          {subView === "leaderboard" && (
            <>
              <div className="flex items-center rounded border border-hairline bg-subtle p-0.5 text-[10.5px]">
                <button
                  type="button"
                  onClick={() => setGroupBy("trader")}
                  className={`rounded px-2 py-0.5 font-semibold ${
                    groupBy === "trader" ? "bg-panel text-gold" : "text-ink2 hover:text-ink1"
                  }`}
                >
                  游资归并
                </button>
                <button
                  type="button"
                  onClick={() => setGroupBy("branch")}
                  className={`rounded px-2 py-0.5 font-semibold ${
                    groupBy === "branch" ? "bg-panel text-gold" : "text-ink2 hover:text-ink1"
                  }`}
                >
                  单营业部
                </button>
              </div>
              <label className="flex cursor-pointer items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] text-ink1">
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
            className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] font-semibold text-ink1 hover:border-optic"
          >
            <ShieldCheck className="h-3 w-3 text-gold" />
            {isAdmin ? "席位打标管理" : "查看席位词典"}
          </button>
        </div>
      </div>

      {/* Main Content */}
      {subView === "emerging" ? (
        <div className="panel-card min-h-0 flex-1 space-y-2 overflow-y-auto p-3">
          <div className="text-[11px] text-ink2">
            自动统计近 {days} 日龙虎榜中买额靠前、尚未归属到具体游资名下的高活跃营业部，可一键点开流水或由管理员打标入榜：
          </div>
          {emerging.length === 0 ? (
            <div className="py-12 text-center text-ink2">当前窗口暂无未打标活跃大额席位</div>
          ) : (
            <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
              {emerging.map((em) => (
                <div
                  key={em.seat_name}
                  className="flex items-center justify-between gap-2 rounded-lg border border-hairline/80 bg-subtle/40 p-2.5"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => openSeatDossier(em.seat_name)}
                        className="truncate font-bold text-optic hover:underline"
                      >
                        {em.seat_name}
                      </button>
                      <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[9.5px] text-ink2">
                        {em.appearances}次 · {em.latest_trade_date}
                      </span>
                    </div>
                    <div className="font-mono-num flex flex-wrap items-center gap-3 text-[10.5px] text-ink2">
                      <span>
                        总买 <b className="text-up">{em.total_buy_yi.toFixed(2)}亿</b>
                      </span>
                      <span>
                        次日胜率{" "}
                        <b className="text-ink1">
                          {em.t1_win_rate !== null ? `${em.t1_win_rate.toFixed(0)}%` : "待验证"}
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
                        className="inline-flex shrink-0 items-center gap-1 rounded border border-gold/45 bg-gold/15 px-2 py-1 text-[10.5px] font-bold text-gold hover:bg-gold/25"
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
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-2.5 overflow-hidden lg:grid-cols-12">
          {/* Left: Ranked seats */}
          <div className="panel-card flex min-h-0 flex-col gap-2 p-2.5 lg:col-span-5">
            <div className="flex items-center gap-1.5">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-ink2" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="搜游资或营业部（如 彩田路）"
                  className="w-full rounded border border-hairline bg-subtle py-1 pl-7 pr-2 text-[11px] text-ink1 outline-none focus:border-optic"
                />
              </div>
              <select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value)}
                className="rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 outline-none focus:border-optic"
              >
                <option value="win_rate">按次日胜率</option>
                <option value="avg_pct">按次日均益</option>
                <option value="buy_yi">按买入总额</option>
                <option value="appearances">按上榜次数</option>
              </select>
            </div>

            {loading ? (
              <div className="py-10 text-center text-ink2">正在统计近 {days} 日龙虎榜胜率与盈亏...</div>
            ) : items.length === 0 ? (
              <div className="py-10 text-center text-ink2">当前筛选条件下暂无符合席位记录</div>
            ) : (
              <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-1">
                {items.map((it) => {
                  const active = it.key === selectedKey;
                  return (
                    <button
                      key={it.key}
                      type="button"
                      onClick={() => setSelectedKey(it.key)}
                      className={`w-full rounded-lg border p-2 text-left transition-colors ${
                        active
                          ? "border-optic/60 bg-optic/10"
                          : "border-hairline/80 bg-subtle/40 hover:bg-subtle"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-1.5">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span className="rounded border border-gold/40 bg-gold/15 px-1 py-0.5 text-[9px] font-bold text-gold">
                            {it.tier}级
                          </span>
                          <span className="truncate font-bold text-ink1">{it.display_name}</span>
                          {it.branches.length > 1 && (
                            <span className="font-mono-num rounded bg-subtle px-1 text-[9px] text-ink2">
                              {it.branches.length}席
                            </span>
                          )}
                        </div>
                        <span className="font-mono-num shrink-0 text-[10px] font-bold text-up">
                          买 {it.total_buy_yi.toFixed(2)}亿
                        </span>
                      </div>
                      <div className="font-mono-num mt-1 flex items-center justify-between text-[10px] text-ink2">
                        <span>
                          次日胜率{" "}
                          <b className="text-ink1">
                            {it.t1_win_rate !== null ? `${it.t1_win_rate.toFixed(0)}%` : "待验"}
                          </b>
                        </span>
                        <span>
                          T+1{" "}
                          <b className={(it.t1_close_avg_pct ?? 0) >= 0 ? "text-up" : "text-down"}>
                            {it.t1_close_avg_pct !== null ? fmtPct(it.t1_close_avg_pct) : "--"}
                          </b>
                        </span>
                        <span>
                          T+3{" "}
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

          {/* Right: Selected seat 60D trade ledger */}
          <div className="panel-card flex min-h-0 flex-col gap-2.5 overflow-y-auto p-3 lg:col-span-7">
            {loadingDetail && !detail ? (
              <div className="py-12 text-center text-ink2">正在调取该席位交易流水与 T+1/T+3 盈亏...</div>
            ) : !detail ? (
              <div className="py-12 text-center text-ink2">请在左侧选择一位游资或营业部查看交易记录</div>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-extrabold text-ink1">{detail.trader_name}</span>
                      <span className="rounded border border-optic/40 bg-optic/15 px-1.5 py-0.5 text-[10px] font-bold text-optic">
                        {detail.style_tag}
                      </span>
                    </div>
                    <p className="mt-0.5 text-[10.5px] text-ink2">{detail.style_verdict}</p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <FollowToggleButton
                      targetType="SEAT"
                      targetKey={selectedKey || detail.trader_name}
                      targetName={detail.trader_name}
                      size="xs"
                      followedLabel="已关注"
                      unfollowedLabel="关注席位"
                    />
                    <button
                      type="button"
                      onClick={() => openSeatDossier(detail.trader_name)}
                      className="rounded border border-gold/45 bg-gold/10 px-2 py-1 text-[10.5px] font-semibold text-gold hover:bg-gold/20"
                    >
                      弹出完整档案
                    </button>
                  </div>
                </div>

                {/* Metrics Grid */}
                <div className="font-mono-num grid grid-cols-2 gap-2 sm:grid-cols-5">
                  <div className="rounded bg-subtle px-2 py-1.5">
                    <div className="text-[9.5px] text-ink2">次日胜率</div>
                    <div className="font-bold text-ink1">
                      {detail.stats.next_win_rate_pct !== null
                        ? `${detail.stats.next_win_rate_pct.toFixed(0)}%`
                        : "待验"}
                    </div>
                  </div>
                  <div className="rounded bg-subtle px-2 py-1.5">
                    <div className="text-[9.5px] text-ink2">次日开盘</div>
                    <div className={(detail.stats.next_open_avg_pct ?? 0) >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                      {detail.stats.next_open_avg_pct !== null ? fmtPct(detail.stats.next_open_avg_pct) : "--"}
                    </div>
                  </div>
                  <div className="rounded bg-subtle px-2 py-1.5">
                    <div className="text-[9.5px] text-ink2">次日均收</div>
                    <div className={(detail.stats.next_close_avg_pct ?? 0) >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                      {detail.stats.next_close_avg_pct !== null ? fmtPct(detail.stats.next_close_avg_pct) : "--"}
                    </div>
                  </div>
                  <div className="rounded bg-subtle px-2 py-1.5">
                    <div className="text-[9.5px] text-ink2">3日均益</div>
                    <div className={(detail.stats.t3_close_avg_pct ?? 0) >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                      {detail.stats.t3_close_avg_pct !== null && detail.stats.t3_close_avg_pct !== undefined
                        ? fmtPct(detail.stats.t3_close_avg_pct)
                        : "--"}
                    </div>
                  </div>
                  <div className="rounded bg-subtle px-2 py-1.5">
                    <div className="text-[9.5px] text-ink2">大面率</div>
                    <div className="font-bold text-purpleWarn">
                      {detail.stats.noodle_rate_pct !== null && detail.stats.noodle_rate_pct !== undefined
                        ? `${detail.stats.noodle_rate_pct.toFixed(0)}%`
                        : "--"}
                    </div>
                  </div>
                </div>

                {detail.branches && detail.branches.length > 0 && (
                  <div className="flex flex-wrap gap-1 text-[10px]">
                    {detail.branches.map((br) => (
                      <span
                        key={br.seat_name}
                        className="rounded border border-hairline bg-subtle/60 px-1.5 py-0.5 text-ink2"
                      >
                        {br.seat_name} ({br.count}次)
                      </span>
                    ))}
                  </div>
                )}

                <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-1">
                  {detail.recent_trades.map((tr, idx) => (
                    <div
                      key={`${tr.trade_date}-${tr.symbol}-${idx}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded border border-hairline/70 bg-subtle/40 px-2.5 py-1.5"
                    >
                      <div className="flex min-w-0 items-center gap-1.5">
                        <span className="font-mono-num text-[10px] text-ink2">{tr.trade_date.slice(5)}</span>
                        <span
                          className={`rounded px-1 py-0.5 text-[9.5px] font-bold ${
                            tr.side === "BUY" ? "bg-up/15 text-up" : "bg-down/15 text-down"
                          }`}
                        >
                          {tr.side === "BUY" ? "买" : "卖"}
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            inspectStock
                              ? inspectStock(tr.symbol, {
                                  title: `${detail.trader_name} 近期上榜标的`,
                                  items: detail.recent_trades.map((x) => ({
                                    symbol: x.symbol,
                                    name: x.name,
                                    tag: `${x.trade_date.slice(5)} ${x.side === "BUY" ? "买" : "卖"}`,
                                  })),
                                })
                              : onSelectStock(tr.symbol)
                          }
                          title="点击原地查看个股K线与情报详情"
                          className="inline-flex items-center gap-1 font-bold text-ink1 hover:text-optic hover:underline"
                        >
                          {tr.name}
                          <LineChart className="h-3 w-3 text-optic" />
                        </button>
                        <span className="rounded bg-subtle px-1 text-[9.5px] text-ink2">{tr.auth_label}</span>
                      </div>
                      <div className="font-mono-num flex items-center gap-2.5 text-[10.5px]">
                        <span className={tr.net_wan >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                          {fmtWan(tr.net_wan)}
                        </span>
                        {tr.next_close_pct !== null && (
                          <span className={tr.next_close_pct >= 0 ? "text-up" : "text-down"}>
                            T+1 {fmtPct(tr.next_close_pct)}
                          </span>
                        )}
                        {tr.t3_close_pct !== null && tr.t3_close_pct !== undefined && (
                          <span className={tr.t3_close_pct >= 0 ? "text-up" : "text-down"}>
                            T+3 {fmtPct(tr.t3_close_pct)}
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        </div>
      )}

      <SeatAliasAdminModal
        open={aliasOpen}
        prefillPattern={prefillPattern}
        onOpenChange={setAliasOpen}
        onChanged={() => void loadData()}
      />
    </div>
  );
}
