"use client";

import { useEffect, useState } from "react";
import { Flame, Gavel, RefreshCw, Star, Target, TrendingUp, X } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type { AuctionScanItem, IntelHotRankBoard, LimitRadarItem, ResearchPoolItem } from "@/types/terminal";

export function LeftWatchlistPane() {
  const leftTab = useTerminalStore((s) => s.leftTab);
  const setLeftTab = useTerminalStore((s) => s.setLeftTab);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const watchlistGroups = useTerminalStore((s) => s.watchlistGroups);
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const researchPool = useTerminalStore((s) => s.researchPool);
  const setCustomPrices = useTerminalStore((s) => s.setCustomPrices);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const liveTicks = useRealtimeTickStore((s) => s.liveTicks);
  const tickFlash = useRealtimeTickStore((s) => s.tickFlash);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [selectedGroup, setSelectedGroup] = useState("全部");
  const [strongList, setStrongList] = useState<LimitRadarItem[]>([]);
  const [auctionList, setAuctionList] = useState<AuctionScanItem[]>([]);
  const [hotBoard, setHotBoard] = useState<IntelHotRankBoard | null>(null);
  const [hotSource, setHotSource] = useState("ALL");
  const [hotRefreshing, setHotRefreshing] = useState(false);

  useEffect(() => {
    let alive = true;
    api
      .getWatchlist(accessToken)
      .then((res) => alive && setWatchlist(res.groups, res.items))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [accessToken, setWatchlist]);

  useEffect(() => {
    if (leftTab === "strong") {
      api
        .limitRadar()
        .then(setStrongList)
        .catch(() => {});
    } else if (leftTab === "auction") {
      api
        .auctionScan()
        .then(setAuctionList)
        .catch(() => {});
    } else if (leftTab === "hot") {
      api
        .intelHotRanks(hotSource, 30)
        .then(setHotBoard)
        .catch(() => {});
    }
  }, [leftTab, hotSource]);

  const handleRefreshHot = async () => {
    if (hotRefreshing) return;
    setHotRefreshing(true);
    try {
      await api.intelRefresh("intraday", accessToken);
      const res = await api.intelHotRanks(hotSource, 30);
      setHotBoard(res);
      pushToast({ title: "全网与社区人气榜已更新", tone: "success" });
    } catch {
      pushToast({ title: "刷新暂不可用，继续展示本地缓存", tone: "warn" });
    } finally {
      setHotRefreshing(false);
    }
  };

  const filteredWatch =
    selectedGroup === "全部"
      ? watchlistItems
      : watchlistItems.filter((x) => x.group_name === selectedGroup);

  const handleRemove = async (e: React.MouseEvent, sym: string, name: string) => {
    e.stopPropagation();
    if (!accessToken) {
      redirectToLogin("登录后可编辑和管理个人自选股列表");
      return;
    }
    try {
      const res = await api.removeWatchlist(accessToken, sym);
      setWatchlist(res.groups, res.items);
      pushToast({ title: `已移出自选：${name}`, tone: "info" });
    } catch (err) {
      pushToast({ title: "移除失败", description: String(err), tone: "danger" });
    }
  };

  const handleSelectPlanStock = (item: ResearchPoolItem) => {
    setCustomPrices({
      trig: Number(((item.strike_low + item.strike_high) / 2).toFixed(2)),
      stop: item.stop_price,
      target: item.target_price,
    });
    selectStock(item.symbol, false);
  };

  return (
    <aside className="flex h-full w-full shrink-0 flex-col border-b border-hairline bg-rail lg:border-b-0 lg:border-r">
      {/* Compact 5-Tab Header (自选 / 作战 / 强势 / 竞价 / 人气) */}
      <div className="grid grid-cols-5 border-b border-hairline text-[11px]">
        <button
          type="button"
          onClick={() => setLeftTab("watchlist")}
          className={`flex items-center justify-center gap-0.5 py-2 font-medium transition-colors ${
            leftTab === "watchlist"
              ? "border-b-2 border-optic text-ink1"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <Star className="h-3 w-3 text-gold" />
          自选
        </button>
        <button
          type="button"
          onClick={() => setLeftTab("plan")}
          className={`relative flex items-center justify-center gap-0.5 py-2 font-medium transition-colors ${
            leftTab === "plan"
              ? "border-b-2 border-gold text-ink1 font-bold"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <Target className="h-3 w-3 text-gold" />
          作战
          {researchPool.length > 0 && (
            <span className="font-mono-num rounded-full bg-gold/20 px-1 text-[8.5px] font-bold text-gold">
              {researchPool.length}
            </span>
          )}
        </button>
        <button
          type="button"
          onClick={() => setLeftTab("strong")}
          className={`flex items-center justify-center gap-0.5 py-2 font-medium transition-colors ${
            leftTab === "strong"
              ? "border-b-2 border-up text-ink1"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <Flame className="h-3 w-3 text-up" />
          强势
        </button>
        <button
          type="button"
          onClick={() => setLeftTab("auction")}
          className={`flex items-center justify-center gap-0.5 py-2 font-medium transition-colors ${
            leftTab === "auction"
              ? "border-b-2 border-optic text-ink1"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <Gavel className="h-3 w-3 text-optic" />
          竞价
        </button>
        <button
          type="button"
          onClick={() => setLeftTab("hot")}
          className={`flex items-center justify-center gap-0.5 py-2 font-medium transition-colors ${
            leftTab === "hot"
              ? "border-b-2 border-purpleWarn text-ink1"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <TrendingUp className="h-3 w-3 text-purpleWarn" />
          人气
        </button>
      </div>

      {/* Hot Rank Source Filter Pills */}
      {leftTab === "hot" && (
        <div className="flex items-center justify-between gap-1 border-b border-hairline px-2 py-1.5">
          <div className="flex flex-wrap items-center gap-1">
            <button
              type="button"
              onClick={() => setHotSource("ALL")}
              className={`rounded px-1.5 py-0.5 text-[10px] transition-colors ${
                hotSource === "ALL"
                  ? "bg-purpleWarn/20 font-semibold text-purpleWarn"
                  : "text-ink2 hover:bg-subtle hover:text-ink1"
              }`}
            >
              综合
            </button>
            {(hotBoard?.available_sources ?? []).map((src) => (
              <button
                key={src.id}
                type="button"
                onClick={() => setHotSource(src.id)}
                className={`rounded px-1.5 py-0.5 text-[10px] transition-colors ${
                  hotSource === src.id
                    ? "bg-purpleWarn/20 font-semibold text-purpleWarn"
                    : "text-ink2 hover:bg-subtle hover:text-ink1"
                }`}
              >
                {src.label.replace("人气榜", "").replace("人气", "")}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={handleRefreshHot}
            disabled={hotRefreshing}
            title="刷新人气榜"
            className="shrink-0 rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
          >
            <RefreshCw className={`h-3 w-3 ${hotRefreshing ? "animate-spin text-optic" : ""}`} />
          </button>
        </div>
      )}

      {/* Watchlist Group Filter Pills */}
      {leftTab === "watchlist" && (
        <div className="flex flex-wrap items-center gap-1 border-b border-hairline px-2 py-1.5">
          {watchlistGroups.map((g) => (
            <button
              key={g}
              type="button"
              onClick={() => setSelectedGroup(g)}
              className={`rounded px-1.5 py-0.5 text-[10.5px] transition-colors ${
                selectedGroup === g
                  ? "bg-optic/15 font-semibold text-optic"
                  : "text-ink2 hover:bg-subtle hover:text-ink1"
              }`}
            >
              {g}
            </button>
          ))}
        </div>
      )}

      {/* Column Header */}
      <div className="grid grid-cols-12 border-b border-hairline px-2.5 py-1 text-[10px] text-ink2">
        <span className={leftTab === "hot" ? "col-span-7" : "col-span-5"}>
          {leftTab === "hot" ? "排名 / 人气标的" : "名称/代码"}
        </span>
        {leftTab !== "hot" && (
          <span className="col-span-3 text-right">
            {leftTab === "auction" ? "竞价价" : "现价"}
          </span>
        )}
        <span className={leftTab === "hot" ? "col-span-5 text-right" : "col-span-4 text-right"}>
          {leftTab === "auction" ? "竞价涨幅" : leftTab === "hot" ? "现价 / 涨跌" : "涨跌幅"}
        </span>
      </div>

      {/* Scrollable Dense Quote List */}
      <div className="min-h-0 flex-1 overflow-y-auto divide-y divide-hairline">
        {leftTab === "plan" &&
          (researchPool.length === 0 ? (
            <div className="space-y-2 px-3 py-8 text-center text-[11px] text-ink2">
              <div className="font-semibold text-ink1">今日作战池暂无标的</div>
              <p>去「选股入池」或「盘后复盘」一键加入作战计划，点票将自动在主图画出低吸与止损线。</p>
              <button
                type="button"
                onClick={() => setActiveView("screener")}
                className="rounded bg-optic/15 px-2.5 py-1 font-semibold text-optic hover:bg-optic hover:text-slate-950"
              >
                前往选股入池 ➔
              </button>
            </div>
          ) : (
            researchPool.map((item) => {
              const sym = item.symbol.toUpperCase();
              const active = sym === activeSymbol.toUpperCase();
              const tick = liveTicks[sym];
              const px = tick?.price ?? item.ai_summary.price;
              const chg = tick?.pct_chg ?? item.ai_summary.pct_chg;
              const inSweet = px >= item.strike_low * 0.995 && px <= item.strike_high * 1.008;
              const nearStop = item.stop_price > 0 && px <= item.stop_price * 1.015;
              return (
                <div
                  key={item.pool_id}
                  onClick={() => handleSelectPlanStock(item)}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: sym, name: item.name });
                  }}
                  className={`cursor-pointer space-y-1 px-2.5 py-2 text-xs transition-colors ${
                    active ? "bg-gold/12 border-l-2 border-l-gold" : "hover:bg-subtle"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <div className="flex min-w-0 items-center gap-1">
                      <span
                        className={`shrink-0 rounded px-1 py-0.5 text-[9px] font-bold ${
                          item.ai_grade === "S"
                            ? "bg-up/20 text-up"
                            : item.ai_grade === "A"
                            ? "bg-optic/20 text-optic"
                            : "bg-gold/20 text-gold"
                        }`}
                      >
                        {item.ai_grade}
                      </span>
                      <span className={`truncate font-bold ${active ? "text-gold" : "text-ink1"}`}>
                        {item.name}
                      </span>
                      {(item.planned_pct ?? 0) > 0 && (
                        <span className="font-mono-num shrink-0 rounded bg-subtle px-1 text-[9px] text-ink2">
                          {item.planned_pct}%仓
                        </span>
                      )}
                    </div>
                    <div className="font-mono-num flex shrink-0 items-center gap-1">
                      <span className="text-[11px] font-medium text-ink1">{fmtPrice(px)}</span>
                      <span
                        className={`rounded px-1 py-0.5 text-[10px] font-semibold ${
                          chg >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                        }`}
                      >
                        {fmtPct(chg)}
                      </span>
                    </div>
                  </div>
                  <div className="font-mono-num flex items-center justify-between text-[9.5px] text-ink2">
                    <span className="text-gold">
                      吸 {fmtPrice(item.strike_low)}~{fmtPrice(item.strike_high)}
                    </span>
                    <span className={nearStop ? "font-bold text-down" : inSweet ? "font-bold text-gold" : "text-down/85"}>
                      {nearStop ? "⚠近止损" : inSweet ? "★已入甜区" : `损 ${fmtPrice(item.stop_price)}`}
                    </span>
                  </div>
                </div>
              );
            })
          ))}

        {leftTab === "watchlist" &&
          filteredWatch.map((item) => {
            const sym = item.symbol.toUpperCase();
            const active = sym === activeSymbol.toUpperCase();
            const tick = liveTicks[sym];
            const flash = tickFlash[sym];
            const px = tick?.price ?? item.price;
            const chg = tick?.pct_chg ?? item.chg ?? 0;
            return (
              <div
                key={item.symbol}
                onClick={() => selectStock(item.symbol, false)}
                onContextMenu={(e) => {
                  e.preventDefault();
                  openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: sym, name: item.name });
                }}
                className={`group grid cursor-pointer grid-cols-12 items-center border-l-2 px-2 py-2 text-xs transition-colors duration-150 ${
                  active
                    ? "border-l-optic bg-optic/10"
                    : "border-l-transparent hover:bg-subtle/75"
                }`}
              >
                <div className="col-span-5 min-w-0">
                  <div className="flex items-center gap-1">
                    <span className={`truncate font-semibold ${active ? "text-optic" : "text-ink1"}`}>
                      {item.name}
                    </span>
                    {item.boards >= 2 && (
                      <span className="font-mono-num shrink-0 rounded bg-up/15 px-1 text-[9px] font-bold text-up">
                        {item.boards}板
                      </span>
                    )}
                  </div>
                  <div className="font-mono-num text-[10px] text-ink2">{item.code}</div>
                </div>

                <div
                  key={flash ? `p-${sym}-${flash.seq}` : `p-${sym}`}
                  className={`font-mono-num col-span-3 rounded px-1 text-right font-medium text-ink1 ${
                    flash ? (flash.dir === "up" ? "tick-flash-up" : "tick-flash-down") : ""
                  }`}
                >
                  {px !== null ? fmtPrice(px) : "--"}
                </div>

                <div className="col-span-4 flex items-center justify-end gap-1">
                  <span
                    className={`font-mono-num rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                      chg > 0
                        ? "bg-up/15 text-up"
                        : chg < 0
                        ? "bg-down/15 text-down"
                        : "bg-subtle text-ink2"
                    }`}
                  >
                    {item.chg !== null || tick ? fmtPct(chg) : "--"}
                  </span>
                  <button
                    type="button"
                    onClick={(e) => handleRemove(e, item.symbol, item.name)}
                    title="移出自选"
                    className="hidden rounded p-0.5 text-ink2 hover:text-up group-hover:inline-flex"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </div>
              </div>
            );
          })}

        {leftTab === "strong" &&
          strongList.map((item) => {
            const active = item.symbol.toUpperCase() === activeSymbol.toUpperCase();
            return (
              <div
                key={item.symbol}
                onClick={() => selectStock(item.symbol, false)}
                onContextMenu={(e) => {
                  e.preventDefault();
                  openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
                }}
                className={`grid cursor-pointer grid-cols-12 items-center border-l-2 px-2 py-2 text-xs transition-colors duration-150 ${
                  active
                    ? "border-l-up bg-up/10"
                    : "border-l-transparent hover:bg-subtle/75"
                }`}
              >
                <div className="col-span-6 min-w-0">
                  <div className="flex items-center gap-1">
                    <span className="truncate font-semibold text-ink1">{item.name}</span>
                    <span className="shrink-0 rounded bg-up/15 px-1 text-[9px] font-bold text-up">
                      {item.boards > 0 ? `${item.boards}板` : "趋势"}
                    </span>
                  </div>
                  <div className="flex items-center gap-1 text-[10px] text-ink2">
                    <span>{item.tag}</span>
                    {item.sealTime !== "—" && (
                      <span className="font-mono-num text-gold">封{item.sealTime}</span>
                    )}
                  </div>
                </div>
                <div className="font-mono-num col-span-2 text-right text-[10px] text-ink2">
                  {item.sealAmtYi > 0 ? `${item.sealAmtYi.toFixed(1)}亿` : "—"}
                </div>
                <div className="col-span-4 text-right">
                  <span
                    className={`font-mono-num rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                      item.pctChg >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                    }`}
                  >
                    {fmtPct(item.pctChg)}
                  </span>
                </div>
              </div>
            );
          })}

        {leftTab === "auction" &&
          auctionList.map((item) => {
            const active = item.symbol.toUpperCase() === activeSymbol.toUpperCase();
            return (
              <div
                key={item.symbol}
                onClick={() => selectStock(item.symbol, false)}
                onContextMenu={(e) => {
                  e.preventDefault();
                  openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
                }}
                className={`grid cursor-pointer grid-cols-12 items-center border-l-2 px-2 py-2 text-xs transition-colors duration-150 ${
                  active
                    ? "border-l-up bg-up/10"
                    : "border-l-transparent hover:bg-subtle/75"
                }`}
              >
                <div className="col-span-5 min-w-0">
                  <div className="truncate font-semibold text-ink1">{item.name}</div>
                  <div className="text-[10px] text-gold">{item.signal}</div>
                </div>
                <div className="font-mono-num col-span-3 text-right text-ink1">
                  {fmtPrice(item.matchPrice)}
                </div>
                <div className="col-span-4 text-right">
                  <span
                    className={`font-mono-num rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                      item.aucPct >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                    }`}
                  >
                    {fmtPct(item.aucPct)}
                  </span>
                </div>
              </div>
            );
          })}

        {leftTab === "hot" &&
          (hotBoard?.items ?? []).map((item) => {
            const active = item.symbol.toUpperCase() === activeSymbol.toUpperCase();
            const badgeCls =
              item.signal_tone === "warn"
                ? "bg-purpleWarn/15 text-purpleWarn"
                : item.signal_tone === "up"
                ? "bg-up/15 text-up"
                : item.signal_tone === "gold"
                ? "bg-gold/15 text-gold"
                : "bg-subtle text-ink2";
            return (
              <div
                key={`${item.symbol}-${item.rank_num}`}
                onClick={() => selectStock(item.symbol, false)}
                onContextMenu={(e) => {
                  e.preventDefault();
                  openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
                }}
                className={`cursor-pointer space-y-1 border-l-2 px-2 py-2 text-xs transition-colors duration-150 ${
                  active
                    ? "border-l-purpleWarn bg-purpleWarn/10"
                    : "border-l-transparent hover:bg-subtle/75"
                }`}
              >
                <div className="grid grid-cols-12 items-center gap-1">
                  <div className="col-span-7 flex min-w-0 items-center gap-1">
                    <span
                      className={`font-mono-num flex h-4 w-4 shrink-0 items-center justify-center rounded text-[9.5px] font-bold ${
                        item.rank_num <= 3 ? "bg-up/20 text-up" : "bg-subtle text-ink2"
                      }`}
                    >
                      {item.rank_num}
                    </span>
                    <span className={`truncate font-semibold ${active ? "text-optic" : "text-ink1"}`}>
                      {item.name}
                    </span>
                    {item.rank_change > 0 && (
                      <span className="font-mono-num shrink-0 text-[9.5px] font-bold text-up">
                        ↑{item.rank_change}
                      </span>
                    )}
                    {item.boards >= 1 && (
                      <span className="font-mono-num shrink-0 rounded bg-up/15 px-1 text-[9px] font-bold text-up">
                        {item.boards}板
                      </span>
                    )}
                  </div>
                  <div className="col-span-5 flex items-center justify-end gap-1">
                    {item.price !== null && (
                      <span className="font-mono-num text-[10.5px] text-ink2">
                        {fmtPrice(item.price)}
                      </span>
                    )}
                    <span
                      className={`font-mono-num rounded px-1 py-0.5 text-[10.5px] font-semibold ${
                        (item.pct_chg ?? 0) > 0
                          ? "bg-up/15 text-up"
                          : (item.pct_chg ?? 0) < 0
                          ? "bg-down/15 text-down"
                          : "bg-subtle text-ink2"
                      }`}
                    >
                      {item.pct_chg !== null ? fmtPct(item.pct_chg) : "--"}
                    </span>
                  </div>
                </div>
                <div className="flex items-center justify-between gap-1 text-[9.5px]">
                  <div className="flex min-w-0 items-center gap-1">
                    <span className={`shrink-0 rounded px-1 py-0.5 font-semibold ${badgeCls}`}>
                      {item.signal_label}
                    </span>
                    {item.lhb_profile && (
                      <span className="truncate rounded bg-subtle px-1 py-0.5 text-ink2">
                        {item.lhb_profile}
                      </span>
                    )}
                  </div>
                  <span className="shrink-0 text-ink2/80">{item.sources[0] || "综合"}</span>
                </div>
              </div>
            );
          })}
      </div>

      {/* Footer Hint */}
      <div className="border-t border-hairline px-2.5 py-1.5 text-[10px] text-ink2">
        ↑/↓ 翻股 · 右键菜单 · 拖边缘可调宽
      </div>
    </aside>
  );
}
