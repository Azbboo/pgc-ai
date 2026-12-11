"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ChevronDown, ChevronUp, Flame, RefreshCw, Sparkles } from "lucide-react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import {
  sectorResonanceApi,
  type MainlinesComparePayload,
  type SectorConstituentItem,
  type SectorHistoryPayload,
  type SectorResonanceBoardPayload,
  type SectorResonanceSortKey,
} from "@/lib/sectorResonanceApi";
import { useAuthStore, useTerminalStore, type QuickViewQueueContext } from "@/stores/useTerminalStore";
import { ThemeConstituentsPanel } from "./ThemeConstituentsPanel";
import { ThemeMainlineCompareChart } from "./ThemeMainlineCompareChart";
import {
  fmtYiSigned,
  ThemeSectorSidebar,
  themeStageBadgeCls,
  type ThemeDimKey,
} from "./ThemeSectorSidebar";
import { ThemeTrendCapitalCharts, type ThemeHorizonKey } from "./ThemeTrendCapitalCharts";

/**
 * Unified Theme & Industry Master-Detail Workstation:
 * - Dynamic Top 5~6 true market mainlines strip + collapsible multi-mainline rotation comparison
 * - Left: Real Concepts (noise-filtered) / Standard Industries + multi-horizon sort pills
 * - Right: Synced Trend vs Benchmark + Daily MF Net Inflow & Crowding Share + Capital/LHB + Inline Tier Screener
 */
export function ThemeRadarWorkstation() {
  const router = useRouter();
  const accessToken = useAuthStore((s) => s.accessToken);
  const openGuestAuthGate = useGuestAuthGate();
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const targetThemeQuery = useTerminalStore((s) => s.targetThemeQuery);
  const consumeTargetThemeQuery = useTerminalStore((s) => s.consumeTargetThemeQuery);

  const [dimension, setDimension] = useState<ThemeDimKey>("CONCEPT");
  const [sortBy, setSortBy] = useState<SectorResonanceSortKey>("resonance");
  const [searchQ, setSearchQ] = useState("");
  const [selectedCode, setSelectedCode] = useState<string>("");
  const [horizon, setHorizon] = useState<ThemeHorizonKey>("20");
  const [expandedDetail, setExpandedDetail] = useState(false);

  const [showCompare, setShowCompare] = useState(false);
  const [compareDays, setCompareDays] = useState(20);
  const [compareData, setCompareData] = useState<MainlinesComparePayload | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);

  const [board, setBoard] = useState<SectorResonanceBoardPayload | null>(null);
  const [boardLoading, setBoardLoading] = useState(true);
  const [history, setHistory] = useState<SectorHistoryPayload | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [members, setMembers] = useState<SectorConstituentItem[]>([]);
  const [membersLoading, setMembersLoading] = useState(false);
  const [pendingJumpQuery, setPendingJumpQuery] = useState<string | null>(null);

  const boardSeq = useRef(0);
  const detailSeq = useRef(0);

  useEffect(() => {
    if (!targetThemeQuery) return;
    setSearchQ(targetThemeQuery);
    setPendingJumpQuery(targetThemeQuery);
    consumeTargetThemeQuery();
  }, [targetThemeQuery, consumeTargetThemeQuery]);

  const loadBoard = useCallback(() => {
    const seq = ++boardSeq.current;
    setBoardLoading(true);
    sectorResonanceApi
      .getBoard({ level: dimension, sort_by: sortBy, q: searchQ.trim(), limit: 80 })
      .then((res) => {
        if (seq !== boardSeq.current) return;
        setBoard(res);
        setSelectedCode((prev) => {
          if (pendingJumpQuery) {
            const qLow = pendingJumpQuery.toLowerCase();
            const hit = res.sectors.find(
              (s) => s.sector_name.toLowerCase().includes(qLow) || s.sector_code.toLowerCase() === qLow
            );
            if (hit) {
              setPendingJumpQuery(null);
              return hit.sector_code;
            }
          }
          if (prev && res.sectors.some((s) => s.sector_code === prev)) return prev;
          return res.focus_top5[0]?.sector_code || res.sectors[0]?.sector_code || "";
        });
      })
      .catch(() => {})
      .finally(() => {
        if (seq === boardSeq.current) setBoardLoading(false);
      });
  }, [dimension, sortBy, searchQ, pendingJumpQuery]);

  useEffect(() => {
    const timer = window.setTimeout(() => loadBoard(), searchQ ? 180 : 0);
    return () => window.clearTimeout(timer);
  }, [loadBoard, searchQ]);

  const effectiveLevel = (
    board?.level === "INDUSTRY" || board?.level === "CONCEPT" ? board.level : dimension
  ) as ThemeDimKey;

  useEffect(() => {
    if (!selectedCode) {
      setHistory(null);
      setMembers([]);
      return;
    }
    const seq = ++detailSeq.current;
    const reqDays = horizon === "intraday" ? 20 : Number(horizon);
    setHistoryLoading(true);
    setMembersLoading(true);
    Promise.all([
      sectorResonanceApi.getHistory(selectedCode, { level: effectiveLevel, days: reqDays }),
      sectorResonanceApi.getMembers(selectedCode, { level: effectiveLevel, limit: 80 }),
    ])
      .then(([histRes, memRes]) => {
        if (seq !== detailSeq.current) return;
        setHistory(histRes);
        setMembers(memRes.items || []);
      })
      .catch(() => {})
      .finally(() => {
        if (seq === detailSeq.current) {
          setHistoryLoading(false);
          setMembersLoading(false);
        }
      });
  }, [selectedCode, effectiveLevel, horizon]);

  useEffect(() => {
    if (!showCompare) return;
    let alive = true;
    setCompareLoading(true);
    sectorResonanceApi
      .getMainlinesCompare({ level: effectiveLevel, days: compareDays, top_n: 6 })
      .then((res) => alive && setCompareData(res))
      .catch(() => {})
      .finally(() => alive && setCompareLoading(false));
    return () => {
      alive = false;
    };
  }, [showCompare, effectiveLevel, compareDays]);

  const sectors = useMemo(() => board?.sectors ?? [], [board?.sectors]);
  const mainlines = useMemo(() => board?.focus_top5 ?? [], [board?.focus_top5]);
  const selectedSector = useMemo(
    () =>
      sectors.find((s) => s.sector_code === selectedCode) ??
      mainlines.find((s) => s.sector_code === selectedCode) ??
      sectors[0] ??
      null,
    [sectors, mainlines, selectedCode]
  );

  const handleAddWatchlist = useCallback(
    async (symbol: string, name: string) => {
      if (!accessToken) {
        openGuestAuthGate("登录后可将题材核心标的加入自选池");
        return;
      }
      try {
        const res = await api.addWatchlist(accessToken, symbol);
        if (res?.items) setWatchlist(res.groups ?? [], res.items);
        pushToast({ title: `已将 ${name} 加入自选`, tone: "success" });
      } catch (err) {
        pushToast({ title: "加入自选失败", description: String(err), tone: "danger" });
      }
    },
    [accessToken, openGuestAuthGate, pushToast, setWatchlist]
  );

  const handleAddBattlePlan = useCallback(
    async (symbol: string, name: string) => {
      if (!accessToken) {
        openGuestAuthGate("登录后可将题材核心标的加入明日作战池");
        return;
      }
      try {
        const pool = await api.addResearchPool(
          accessToken,
          [symbol],
          `题材雷达:${selectedSector?.sector_name || "主线"}`
        );
        setResearchPool(pool);
        pushToast({ title: `已将 ${name} 加入明日作战池`, tone: "success" });
      } catch (err) {
        pushToast({ title: "加入作战池失败", description: String(err), tone: "danger" });
      }
    },
    [accessToken, openGuestAuthGate, pushToast, selectedSector?.sector_name, setResearchPool]
  );

  const handleQuickViewStock = useCallback(
    (symbol: string, queue: QuickViewQueueContext) => selectStock(symbol, true, queue),
    [selectStock]
  );

  const cap = history?.capital_summary ?? {};
  const lhbActive = cap.lhb_active_stocks ?? [];
  const catalysts = history?.catalysts ?? [];

  return (
    <div className="flex flex-col bg-app lg:h-full lg:min-h-0 lg:overflow-hidden">
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail px-3.5 py-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5">
            <Flame className="h-4 w-4 text-up" />
            <span className="text-xs font-bold text-ink1">题材与主线雷达</span>
            {board?.trade_date && (
              <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                {board.trade_date}
              </span>
            )}
          </div>
          <div className="hidden h-4 w-px bg-hairline md:block" />
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[10.5px] font-semibold text-ink2">当下真主线</span>
            {mainlines.slice(0, 6).map((m) => (
              <button
                key={m.sector_code}
                type="button"
                onClick={() => setSelectedCode(m.sector_code)}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 text-[11px] transition-colors ${
                  m.sector_code === selectedSector?.sector_code
                    ? "border-optic bg-optic/15 font-semibold text-ink1"
                    : "border-hairline bg-panel text-ink1 hover:border-optic/50"
                }`}
              >
                <span className="max-w-[96px] truncate">{m.sector_name}</span>
                <span className={`font-mono-num font-bold ${m.avg_pct >= 0 ? "text-up" : "text-down"}`}>
                  {fmtPct(m.avg_pct)}
                </span>
                <span className={`hidden rounded border px-1 py-0.2 text-[9px] font-semibold xl:inline ${themeStageBadgeCls(m.lifecycle_stage)}`}>
                  {m.lifecycle_label}
                </span>
              </button>
            ))}
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onClick={() => setShowCompare((v) => !v)}
            className={`inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
              showCompare
                ? "border-optic bg-optic text-slate-950"
                : "border-hairline bg-panel text-ink1 hover:border-optic/60"
            }`}
          >
            多主线轮动对比
            {showCompare ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>
          <button
            type="button"
            onClick={loadBoard}
            disabled={boardLoading}
            title="刷新题材数据"
            className="flex h-7 w-7 items-center justify-center rounded-md border border-hairline bg-panel text-ink2 hover:text-ink1"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${boardLoading ? "animate-spin text-optic" : ""}`} />
          </button>
        </div>
      </header>

      {showCompare && (
        <div className="shrink-0 border-b border-hairline bg-app/80 px-3.5 py-2.5">
          <ThemeMainlineCompareChart
            data={compareData}
            loading={compareLoading}
            days={compareDays}
            selectedCode={selectedSector?.sector_code || ""}
            onChangeDays={setCompareDays}
            onSelectSector={(code) => setSelectedCode(code)}
          />
        </div>
      )}

      <div className="flex min-h-0 flex-1 flex-col lg:flex-row lg:overflow-hidden">
        {!expandedDetail && (
          <ThemeSectorSidebar
            dimension={dimension}
            sortBy={sortBy}
            searchQ={searchQ}
            sectors={sectors}
            selectedCode={selectedSector?.sector_code || ""}
            loading={boardLoading}
            onChangeDimension={setDimension}
            onChangeSortBy={setSortBy}
            onChangeSearchQ={setSearchQ}
            onSelectSector={setSelectedCode}
          />
        )}

        <main className="min-w-0 flex-1 space-y-3 overflow-y-auto p-3.5">
          {!selectedSector ? (
            <div className="panel-card flex h-[280px] items-center justify-center text-xs text-ink2">
              请从左侧选择一个实战题材或标准行业查看走势、资金与成分股梯队
            </div>
          ) : (
            <>
              <section className="panel-card space-y-3 p-3.5">
                <div className="flex flex-wrap items-start justify-between gap-2 border-b border-hairline pb-2.5">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h1 className="text-base font-bold text-ink1">{selectedSector.sector_name}</h1>
                      <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${themeStageBadgeCls(selectedSector.lifecycle_stage)}`}>
                        {selectedSector.lifecycle_label}
                      </span>
                      {(history?.related_industry || selectedSector.related_industry) && (
                        <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                          关联行业：{history?.related_industry || selectedSector.related_industry}
                        </span>
                      )}
                      <span className="font-mono-num text-[10.5px] text-ink2">
                        共振 {selectedSector.resonance_score.toFixed(0)} 分 · 成分 {selectedSector.member_count} 只
                      </span>
                    </div>
                    {selectedSector.reason_brief && <p className="text-[11px] text-ink2">{selectedSector.reason_brief}</p>}
                  </div>

                  <div className="font-mono-num shrink-0 text-right">
                    <div className={`text-base font-bold ${selectedSector.avg_pct >= 0 ? "text-up" : "text-down"}`}>
                      {fmtPct(selectedSector.avg_pct)}
                    </div>
                    <div className="text-[10.5px] text-ink2">
                      5日超额 <b className={selectedSector.rs_5d_pct >= 0 ? "text-up" : "text-down"}>{fmtPct(selectedSector.rs_5d_pct)}</b>
                      {" · "}20日 <b className={selectedSector.rs_20d_pct >= 0 ? "text-up" : "text-down"}>{fmtPct(selectedSector.rs_20d_pct)}</b>
                    </div>
                  </div>
                </div>

                <ThemeTrendCapitalCharts
                  history={history}
                  loading={historyLoading}
                  horizon={horizon}
                  expanded={expandedDetail}
                  onChangeHorizon={setHorizon}
                  onToggleExpand={() => setExpandedDetail((v) => !v)}
                />

                <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
                  <div className="rounded-lg border border-hairline bg-subtle/60 px-2.5 py-2">
                    <div className="text-[10px] text-ink2">今日主力净流</div>
                    <div className={`font-mono-num mt-0.5 text-sm font-bold ${(cap.mf_1d_yi ?? selectedSector.mf_net_yi) >= 0 ? "text-up" : "text-down"}`}>
                      {fmtYiSigned(cap.mf_1d_yi ?? selectedSector.mf_net_yi)}
                    </div>
                  </div>
                  <div className="rounded-lg border border-hairline bg-subtle/60 px-2.5 py-2">
                    <div className="text-[10px] text-ink2">近 5 日主力累计</div>
                    <div className={`font-mono-num mt-0.5 text-sm font-bold ${(cap.mf_5d_yi ?? selectedSector.mf_net_5d_yi) >= 0 ? "text-up" : "text-down"}`}>
                      {fmtYiSigned(cap.mf_5d_yi ?? selectedSector.mf_net_5d_yi)}
                    </div>
                  </div>
                  <div className="rounded-lg border border-hairline bg-subtle/60 px-2.5 py-2">
                    <div className="text-[10px] text-ink2">成交占比（拥挤度）</div>
                    <div className="font-mono-num mt-0.5 text-sm font-bold text-ink1">
                      {(cap.mkt_share_1d_pct ?? selectedSector.mkt_amt_share_pct).toFixed(2)}%
                      <span className={`ml-1 text-[10px] font-normal ${(cap.mkt_share_delta_5d ?? 0) >= 0 ? "text-up" : "text-down"}`}>
                        ({(cap.mkt_share_delta_5d ?? 0) >= 0 ? "+" : ""}
                        {(cap.mkt_share_delta_5d ?? 0).toFixed(2)}%)
                      </span>
                    </div>
                  </div>
                  <div className="rounded-lg border border-hairline bg-subtle/60 px-2.5 py-2">
                    <div className="text-[10px] text-ink2">近 5 日龙虎榜资金</div>
                    <div className="font-mono-num mt-0.5 flex flex-wrap gap-x-2 text-[11px] font-semibold">
                      <span className="text-ink2">游资 <b className={(cap.lhb_hotmoney_5d_yi ?? 0) >= 0 ? "text-up" : "text-down"}>{fmtYiSigned(cap.lhb_hotmoney_5d_yi)}</b></span>
                      <span className="text-ink2">机构 <b className={(cap.lhb_inst_5d_yi ?? 0) >= 0 ? "text-up" : "text-down"}>{fmtYiSigned(cap.lhb_inst_5d_yi)}</b></span>
                    </div>
                  </div>
                  <div className="col-span-2 rounded-lg border border-hairline bg-subtle/60 px-2.5 py-2 md:col-span-1">
                    <div className="truncate text-[10px] text-ink2">
                      {cap.etf_name ? `关联 ${cap.etf_name} 5日流` : "红盘率 / 涨停家数"}
                    </div>
                    {cap.etf_name ? (
                      <div className={`font-mono-num mt-0.5 text-sm font-bold ${(cap.etf_net_5d_yi ?? 0) >= 0 ? "text-up" : "text-down"}`}>
                        {fmtYiSigned(cap.etf_net_5d_yi)}
                      </div>
                    ) : (
                      <div className="font-mono-num mt-0.5 text-sm font-bold text-ink1">
                        {selectedSector.red_ratio_pct.toFixed(0)}% · <span className="text-up">{selectedSector.zt_cnt}涨停</span>
                      </div>
                    )}
                  </div>
                </div>

                {(catalysts.length > 0 || lhbActive.length > 0) && (
                  <div className="grid grid-cols-1 gap-2 border-t border-hairline/70 pt-2.5 lg:grid-cols-2">
                    {catalysts.length > 0 && (
                      <div className="space-y-1 text-[11px]">
                        <div className="flex items-center gap-1 font-semibold text-ink1">
                          <Sparkles className="h-3 w-3 text-gold" />近期核心催化
                        </div>
                        {catalysts.slice(0, 3).map((c) => (
                          <div key={`${c.trade_date}-${c.title}`} className="flex items-center gap-1.5 text-ink2">
                            <span className="font-mono-num shrink-0 text-[10px] text-ink2/80">{c.trade_date.slice(5)}</span>
                            <span className="truncate">{c.title}</span>
                          </div>
                        ))}
                      </div>
                    )}
                    {lhbActive.length > 0 && (
                      <div className="space-y-1 text-[11px]">
                        <div className="font-semibold text-ink1">近 5 日板块龙虎榜活跃股（点击看 K 线）</div>
                        <div className="flex flex-wrap gap-1.5">
                          {lhbActive.slice(0, 5).map((lk) => (
                            <button
                              key={lk.symbol}
                              type="button"
                              onClick={() => selectStock(lk.symbol, true)}
                              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2 py-0.5 text-[10.5px] hover:border-optic/60"
                            >
                              <span className="font-semibold text-ink1">{lk.name}</span>
                              <span className={`font-mono-num font-bold ${lk.net_yi >= 0 ? "text-up" : "text-down"}`}>{fmtYiSigned(lk.net_yi)}</span>
                              {lk.tags[0] && <span className="text-[9.5px] text-gold">{lk.tags[0]}</span>}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </section>

              <ThemeConstituentsPanel
                sectorCode={selectedSector.sector_code}
                sectorName={selectedSector.sector_name}
                level={effectiveLevel}
                items={members}
                loading={membersLoading}
                onQuickViewStock={handleQuickViewStock}
                onAddWatchlist={(sym, nm) => void handleAddWatchlist(sym, nm)}
                onAddBattlePlan={(sym, nm) => void handleAddBattlePlan(sym, nm)}
                onOpenInScreener={() =>
                  router.push(
                    `/screener?sector=${encodeURIComponent(selectedSector.sector_code)}&level=${effectiveLevel}&name=${encodeURIComponent(selectedSector.sector_name)}`
                  )
                }
                onContextMenu={openStockContextMenu}
              />
            </>
          )}
        </main>
      </div>
    </div>
  );
}
