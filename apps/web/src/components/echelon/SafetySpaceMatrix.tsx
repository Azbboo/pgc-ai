"use client";

import { type MouseEvent, Fragment, useEffect, useMemo, useState } from "react";
import { FetchingBar } from "@/components/shared/FetchingBar";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSheetField } from "@/hooks/useSheetField";
import { AlertTriangle, LineChart, Lock, Pin, ShieldCheck, Sliders, X } from "lucide-react";
import { TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { useRankingTactical } from "@/components/workstation/useRankingTactical";
import { fmtPct } from "@/lib/formatters";
import { api } from "@/lib/api";
import { exportSafetySpacePoster } from "@/lib/safetySpaceExport";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { MarketSearchHit } from "@/types/market";
import type {
  SafetySpaceStockRow,
  SafetySpaceFilterKey,
  SafetySpaceMode,
  SafetySpacePoolKey,
  SafetySpaceSortKey,
} from "@/types/theme";
import { SafetySpaceSandboxDrawer } from "./SafetySpaceSandboxDrawer";
import { SafetySpaceToolbar, type SafetyView } from "./SafetySpaceToolbar";
import { AnomalyAlertRow, SafetyTile, type HoverCell } from "./AnomalyAlertRow";
import css from "./AnomalyAlert.module.css";

export function SafetySpaceMatrix({ tradeDate }: { tradeDate: string }) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const accessToken = useAuthStore((s) => hidden ? null : s.accessToken);
  const owner = useAuthStore((s) => accessToken ? s.authUser?.user_id : undefined);
  const generation = useAuthStore((s) => s.generation);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const latest = useTerminalStore((s) => s.dayIdx === s.rollingDays.length - 1 && s.rollingDays.at(-1)?.iso);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const focusSymbol = useTerminalStore((s) => s.safetySpaceFocusSymbol);
  const setFocusSymbol = useTerminalStore((s) => s.setSafetySpaceFocusSymbol);
  const redirectToLogin = useAuthRedirect();

  const [pool, setPool] = useState<SafetySpacePoolKey>("all_danger");
  const [viewMode, setViewMode] = useState<SafetyView>("alert");
  const [mode, setMode] = useState<SafetySpaceMode>("EXACT");
  const [assumedIdx, setAssumedIdx] = useState<number>(0.0);
  const [sortBy, setSortBy] = useState<SafetySpaceSortKey>("danger_first");
  const [filterMode, setFilterMode] = useState<SafetySpaceFilterKey>("all");
  const [pinnedSymbols, setPinnedSymbols] = useState<string[]>([]);

  const params = {
    trade_date: tradeDate, pool, mode, assumed_index_pct: mode === "EXACT" ? assumedIdx : 0,
    sort_by: sortBy, filter_mode: filterMode, extra_symbols: pinnedSymbols.join(","), limit: 30,
  };
  const { data, isPending: loading, isError: error, refetch, isPlaceholderData, isFetching } = useQuery({
    queryKey: ["safety-space", owner, generation, params] as const,
    placeholderData: (prev, last) =>
      !hidden && last?.queryKey[1] === owner && last?.queryKey[2] === generation && last.queryKey[3].pool === pool
        ? keepPreviousData(prev) : undefined,
    queryFn: async () => {
      const res = await api.echelonSafetySpace(params, accessToken);
      if (tradeDate && res.trade_date && res.trade_date !== tradeDate) throw new Error("所选日期与推演日期不符");
      return res;
    },
    retry: false,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
  const [expandedSymbol, setExpandedSymbol] = useSheetField<string | null>("safety/expanded/" + generation + "/" + tradeDate, null);
  const [hoveredCell, setHoveredCell] = useState<HoverCell>(null);
  const current = !isPlaceholderData && !!data?.is_latest_close && data.trade_date === tradeDate && tradeDate === latest;
  const day = current ? undefined : data?.trade_date || tradeDate;
  const { onTactical, pendingSymbol } = useRankingTactical(tradeDate, !current, "echelon", "异动推演");

  const [searchQ, setSearchQ] = useState("");
  const [searchHits, setSearchHits] = useState<MarketSearchHit[]>([]);

  useEffect(() => {
    if (!focusSymbol) return;
    setPinnedSymbols((prev) => (prev.includes(focusSymbol) ? prev : [focusSymbol, ...prev]));
    setExpandedSymbol(focusSymbol);
    setFocusSymbol(null);
  }, [focusSymbol, setFocusSymbol, setExpandedSymbol]);

  useEffect(() => {
    const q = searchQ.trim();
    setSearchHits([]);
    if (!q) return;
    let active = true;
    const timer = setTimeout(() => {
      api
        .marketSearch(q, 8)
        .then((hits) => active && setSearchHits(hits))
        .catch(() => {});
    }, 160);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [searchQ]);

  useEffect(() => setHoveredCell(null), [data]);

  const rows = useMemo(() => data?.rows ?? [], [data]);
  const queueItems = useMemo(
    () =>
      rows.map((r) => ({
        symbol: r.symbol,
        name: r.name,
        tag: `${r.board_label} · T+10 ${fmtPct(r.cum_10d_pct)}`,
      })),
    [rows]
  );

  const handlePinStock = (hit: MarketSearchHit) => {
    const clean = hit.symbol.toUpperCase();
    setPinnedSymbols((prev) => (prev.includes(clean) ? prev : [clean, ...prev].slice(0, 12)));
    setExpandedSymbol(clean);
    setSearchQ("");
    setSearchHits([]);
  };

  function preview(symbol: string) {
    openQuickView(symbol, { title: "异动推演 · " + (data?.pool_label || ""), items: queueItems, day });
  }

  function menu(e: MouseEvent, row: SafetySpaceStockRow) {
    e.preventDefault();
    openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: row.symbol, name: row.name });
  }

  function unpin(symbol: string) {
    setPinnedSymbols((prev) => prev.filter((s) => s !== symbol));
  }

  function toggle(symbol: string) {
    setExpandedSymbol((prev) => prev === symbol ? null : symbol);
    setHoveredCell(null);
  }

  function sandbox(row: SafetySpaceStockRow) {
    return <SafetySpaceSandboxDrawer row={row} tradeDate={data?.trade_date || tradeDate}
      mode={mode} isLatestClose={current} assumedIndexPct={params.assumed_index_pct}
      onClose={() => setExpandedSymbol(null)} onSelectKline={preview} />;
  }

  return (
    <section className={"relative space-y-2.5 " + css.workspace} data-preview-day={day}>
      <SafetySpaceToolbar
        viewMode={viewMode}
        onViewModeChange={(view) => {
          setViewMode(view);
          setHoveredCell(null);
          if (view === "alert") {
            if (filterMode === "t1_limit_up") setFilterMode("all");
            if (sortBy === "t1_pct" || sortBy === "consec_limit") setSortBy("danger_first");
          }
        }}
        pool={pool}
        onPoolChange={setPool}
        mode={mode}
        onModeChange={setMode}
        assumedIdx={assumedIdx}
        onAssumedIdxChange={setAssumedIdx}
        sortBy={sortBy}
        onSortByChange={setSortBy}
        filterMode={filterMode}
        onFilterModeChange={setFilterMode}
        searchQ={searchQ}
        onSearchQChange={setSearchQ}
        searchHits={searchHits}
        onClearSearch={() => {
          setSearchQ("");
          setSearchHits([]);
        }}
        onPinStock={handlePinStock}
        data={data ?? null}
        tradeDate={tradeDate}
        hoveredCell={hoveredCell}
        onExportPoster={() => !isPlaceholderData && data && exportSafetySpacePoster(data, opticTheme, colorScheme)}
      />

      {data && !data.requires_login && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-2 text-xs text-ink2" role="status">
          <span>按设定阈值模拟价格路径，仅供比较。实际异动认定以交易所公告为准。</span>
          {!!data.missing?.history?.length && (
            <span>近 31 个开市日行情不齐 · {data.missing?.history?.length} 只</span>
          )}
          {!!data.missing?.index?.length && (
            <button
              type="button"
              className="rounded-subtle bg-optic/10 px-2 py-1 text-optic hover:bg-optic/20"
              onClick={() => setMode("SIMPLE")}
            >
              指数待补 {data.missing?.index?.length} 只 · 改用纯涨幅
            </button>
          )}
          {pinnedSymbols
            .filter((symbol) => !rows.some((r) => r.symbol === symbol))
            .map((symbol) => (
              <button
                type="button"
                key={symbol}
                className="inline-flex items-center gap-1 text-gold"
                aria-label={"移除对比 " + symbol}
                onClick={() => unpin(symbol)}
              >
                {symbol.slice(0, 6)} 待补 <X className="size-3" />
              </button>
            ))}
        </div>
      )}
      <div inert={isPlaceholderData} className="overflow-hidden rounded-card border border-hairline bg-panel">
        {data?.requires_login && pool === "watchlist" ? (
          <div className="flex flex-col items-center justify-center gap-2.5 py-12 text-xs text-ink2">
            <Lock className="h-6 w-6 text-optic" />
            <p>登录后即可查看个人「自选股与待买预案」的未来十日异动推演</p>
            <button
              type="button"
              onClick={() => redirectToLogin("登录后查看个人自选股十日异动推演")}
              className="rounded-subtle bg-optic px-3.5 py-1.5 text-xs font-semibold text-[var(--control-ink)] hover:opacity-90"
            >
              立即登录
            </button>
          </div>
        ) : loading && !data ? (
          <div role="status" aria-label="正在推演未来十日异动"><TableRowsSkeleton rows={6} cols={8} /></div>
        ) : error ? (
          <div className="py-10 text-center text-xs text-ink2" role="alert">
            未能载入推演
            <button type="button" onClick={() => void refetch()} className="ml-2 text-optic">
              重试
            </button>
          </div>
        ) : !data?.trade_date ? (
          <div className="py-10 text-center text-xs text-ink2">暂无已收盘行情，请换一个交易日。</div>
        ) : rows.length === 0 ? (
          <div className="py-12 text-center text-xs text-ink2">
            当前条件下暂无可推演标的，可切换股票池或搜索个股进行对比。
          </div>
        ) : viewMode === "alert" ? (
          <table className={css.table} aria-label="高危预警榜">
            <thead>
              <tr>
                <th>标的与状态</th>
                <th>预警级别与判断</th>
                <th>3日常规异动 <span>+20% / +30%</span></th>
                <th>10日/30日严重异动 <span>+100% / +200%</span></th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline">
              {rows.map((row) => (
                <AnomalyAlertRow key={row.symbol} row={row} expanded={expandedSymbol === row.symbol}
                  toggle={() => toggle(row.symbol)} unpin={() => unpin(row.symbol)}
                  preview={() => preview(row.symbol)} onContextMenu={(event) => menu(event, row)}
                  tactical={onTactical} busy={pendingSymbol === row.symbol} hover={setHoveredCell}>
                  {expandedSymbol === row.symbol && sandbox(row)}
                </AnomalyAlertRow>
              ))}
            </tbody>
          </table>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[1120px] border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-hairline bg-up/10 text-[11px] text-ink1">
                  <th className="sticky left-0 z-10 min-w-[195px] bg-panel px-3 py-2.5 font-semibold">
                    股票 / 次日模拟上限
                  </th>
                  {(data?.future_dates ?? []).map((fd) => (
                    <th key={fd.label} className="font-mono-num tabular-nums px-1.5 py-2 text-center font-medium">
                      <div className="text-[11px] font-bold text-ink1">{fd.label}</div>
                      <div className="text-[10px] text-ink2">{fd.mmdd}</div>
                    </th>
                  ))}
                  <th className="px-3 py-2.5 text-right font-semibold">T+10累计可涨</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-hairline">
                {rows.map((row) => {
                  const isExpanded = expandedSymbol === row.symbol;
                  return (
                    <Fragment key={row.symbol}>
                      <tr
                        data-preview-symbol={row.symbol}
                        data-stock-name={row.name}
                        onClick={() => toggle(row.symbol)}
                        onContextMenu={(e) => menu(e, row)}
                        className={`cursor-pointer transition-colors hover:bg-subtle/70 ${
                          isExpanded ? "bg-subtle/80" : ""
                        }`}
                      >
                        <td className="sticky left-0 z-10 bg-panel px-3 py-2">
                          <div className="flex items-center justify-between gap-1.5">
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                <span className="truncate font-bold text-ink1">{row.name}</span>
                                <span className="font-mono-num tabular-nums text-[10px] text-ink2">{row.code}</span>
                                {row.boards > 0 && (
                                  <span className="font-mono-num tabular-nums rounded-subtle bg-up/15 px-1 py-0.2 text-[11px] font-bold text-up">
                                    {row.boards}板
                                  </span>
                                )}
                                {row.is_pinned && (
                                  <button
                                    type="button"
                                    title="取消置顶对比"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      unpin(row.symbol);
                                    }}
                                    className="inline-flex items-center gap-0.5 rounded-subtle bg-optic/15 px-1 text-[11px] text-optic hover:bg-optic/30"
                                  >
                                    <Pin className="h-2.5 w-2.5" />
                                    <X className="h-2.5 w-2.5" />
                                  </button>
                                )}
                              </div>
                              <div className="font-mono-num tabular-nums mt-0.5 flex flex-wrap items-center gap-1.5 text-[10px] text-ink2">
                                <span>
                                  上限{" "}
                                  <b className="text-gold">
                                    {row.t1_safe_cap_price > 0 ? `¥${row.t1_safe_cap_price.toFixed(2)}` : "—"}
                                  </b>
                                </span>
                                <span>· 10日 {fmtPct(row.dev_10d_pct, 0)}</span>
                                {row.risk_level === "DANGER" ? (
                                  <span className="inline-flex items-center gap-0.5 font-semibold text-purpleWarn">
                                    <AlertTriangle className="h-2.5 w-2.5" />
                                    高危
                                  </span>
                                ) : row.risk_level === "SAFE" ? (
                                  <span className="inline-flex items-center gap-0.5 text-optic">
                                    <ShieldCheck className="h-2.5 w-2.5" />
                                    未触及
                                  </span>
                                ) : null}
                              </div>
                            </div>

                            <div className="flex shrink-0 items-center gap-1">
                              <button
                                type="button"
                                title="打开 K 线图"
                                data-preview-target
                                onClick={(e) => {
                                  e.stopPropagation();
                                  preview(row.symbol);
                                }}
                                className="rounded-subtle p-1 text-ink2 hover:bg-subtle hover:text-optic"
                              >
                                <LineChart className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                title="变更推演假设"
                                aria-expanded={isExpanded}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  toggle(row.symbol);
                                }}
                                className={`rounded-subtle p-1 ${
                                  isExpanded
                                    ? "bg-optic/20 text-optic"
                                    : "text-ink2 hover:bg-subtle hover:text-ink1"
                                }`}
                              >
                                <Sliders className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>
                        </td>

                        {(row.days ?? []).map((cell) => (
                          <td key={cell.day_idx} className="px-1 py-1.5 text-center">
                            <SafetyTile cell={cell} name={row.name} hover={setHoveredCell} />
                          </td>
                        ))}

                        <td className="px-3 py-2 text-right">
                          <div
                            className={`font-mono-num tabular-nums text-[13px] font-bold tabular-nums ${
                              row.cum_10d_pct >= 0 ? "text-up" : "text-down"
                            }`}
                          >
                            {fmtPct(row.cum_10d_pct)}
                          </div>
                          <div className="font-mono-num tabular-nums text-[10px] text-ink2">
                            {row.consec_safe_limit_days > 0
                              ? `连板空间 ${row.consec_safe_limit_days}天`
                              : "当前承压"}
                          </div>
                        </td>
                      </tr>

                      {isExpanded && (
                        <tr>
                          <td colSpan={12} className="bg-panel/40 p-2.5">
                            {sandbox(row)}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <FetchingBar active={isFetching} />
    </section>
  );
}
