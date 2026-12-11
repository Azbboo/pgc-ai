"use client";

import { useCallback, useEffect, useState } from "react";
import { Calendar, Play, RefreshCw, RotateCcw, Sunrise } from "lucide-react";
import { TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionDateItem, AuctionMatrixPayload, AuctionOutcomesSummary, AuctionSectorHistoryPayload, AuctionStrategyFilter } from "@/types/callAuction";
import { AuctionCandidateCards } from "./AuctionCandidateCards";
import { AuctionSectorBoard } from "./AuctionSectorBoard";
import { AuctionSectorDiagnosisBar } from "./AuctionSectorDiagnosisBar";
import { AuctionWindVaneStrip } from "./AuctionWindVaneStrip";

interface CallAuctionWorkspaceProps {
  onSelectStock: (symbol: string) => void;
  onAddToPool: (symbol: string, stratLabel: string) => void;
}

export function CallAuctionWorkspace({
  onSelectStock,
  onAddToPool,
}: CallAuctionWorkspaceProps) {
  const authUser = useAuthStore((s) => s.authUser);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [strategyFilter, setStrategyFilter] = useState<AuctionStrategyFilter>("all");
  const [selectedDate, setSelectedDate] = useState<string>("");
  const [selectedSector, setSelectedSector] = useState<string | null>(null);
  const [availableDates, setAvailableDates] = useState<AuctionDateItem[]>([]);
  const [latestDate, setLatestDate] = useState<string>("");

  const [matrix, setMatrix] = useState<AuctionMatrixPayload | null>(null);
  const [allMarketCount, setAllMarketCount] = useState<number>(0);
  const [outcomes, setOutcomes] = useState<AuctionOutcomesSummary | null>(null);
  const [sectorHistory, setSectorHistory] = useState<AuctionSectorHistoryPayload | null>(null);
  const [sectorHistoryLoading, setSectorHistoryLoading] = useState(false);
  const [loading, setLoading] = useState(true);
  const [runningManual, setRunningManual] = useState(false);

  useEffect(() => {
    callAuctionApi
      .getAuctionDates(60)
      .then((res) => {
        setAvailableDates(res.dates ?? []);
        setLatestDate(res.latest_date || "");
      })
      .catch(() => {});
  }, []);

  const fetchMatrix = useCallback(
    async (strat: AuctionStrategyFilter, td: string, sec: string | null, silent = false) => {
      if (!silent) setLoading(true);
      try {
        const [mtx, out] = await Promise.all([
          callAuctionApi.getAuctionMatrix({ trade_date: td || undefined, strategy: strat, sector: sec, include_preview: !td }),
          silent && outcomes ? Promise.resolve(outcomes) : callAuctionApi.getAuctionOutcomes(30),
        ]);
        setMatrix(mtx);
        if (!sec) {
          setAllMarketCount(mtx.strategy_counts?.all ?? mtx.candidates.length);
        }
        setOutcomes(out);
      } catch (err) {
        if (!silent) {
          pushToast({ title: "竞价矩阵加载失败", description: String(err), tone: "danger" });
        }
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [pushToast, outcomes],
  );

  useEffect(() => {
    void fetchMatrix(strategyFilter, selectedDate, selectedSector);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [strategyFilter, selectedDate, selectedSector]);

  // 09:20-09:25 preview (15s) & 09:30-15:00 live relative-gain refresh (30s); disabled on historical replay
  useEffect(() => {
    if (selectedDate || matrix?.is_historical_replay) return;
    const intervalMs =
      matrix?.phase === "PREVIEW_0920_0925"
        ? 15_000
        : matrix?.phase === "FROZEN_0925"
          ? 30_000
          : 0;
    if (!intervalMs) return;
    let alive = true;
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      callAuctionApi
        .getAuctionMatrix({
          strategy: strategyFilter,
          sector: selectedSector,
          include_preview: true,
        })
        .then((res) => {
          if (alive) {
            setMatrix(res);
            if (!selectedSector) {
              setAllMarketCount(res.strategy_counts?.all ?? res.candidates.length);
            }
          }
        })
        .catch(() => {});
    }, intervalMs);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [selectedDate, matrix?.phase, matrix?.is_historical_replay, strategyFilter, selectedSector]);

  useEffect(() => {
    if (!selectedSector) {
      setSectorHistory(null);
      return;
    }
    let alive = true;
    setSectorHistoryLoading(true);
    callAuctionApi
      .getSectorAuctionHistory(selectedSector, {
        trade_date: selectedDate || matrix?.trade_date || undefined,
        days: 10,
      })
      .then((res) => {
        if (alive) setSectorHistory(res);
      })
      .catch(() => {
        if (alive) setSectorHistory(null);
      })
      .finally(() => {
        if (alive) setSectorHistoryLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedSector, selectedDate, matrix?.trade_date]);

  const handleManualRun = async () => {
    setRunningManual(true);
    try {
      const res = await callAuctionApi.triggerManualAuctionRun({
        trade_date: selectedDate || undefined,
        is_frozen: true,
        run_dual_ai: true,
      });
      await fetchMatrix(strategyFilter, selectedDate, selectedSector, true);
      const msg = typeof res?.message === "string" && res.message ? res.message : "已完成 09:25 竞价定格重算";
      pushToast({ title: msg, tone: "success" });
    } catch (err) {
      pushToast({ title: "手动触发竞价重算失败", description: String(err), tone: "danger" });
    } finally {
      setRunningManual(false);
    }
  };

  const isReplay =
    Boolean(selectedDate && latestDate && selectedDate !== latestDate) ||
    Boolean(matrix?.is_historical_replay);
  const activeSectorObj = selectedSector
    ? (matrix?.sector_board ?? []).find(
        (s) => s.theme_code === selectedSector || s.theme_name === selectedSector,
      ) ?? null
    : null;
  const activeSectorName = selectedSector
    ? activeSectorObj?.theme_name || sectorHistory?.theme_name || selectedSector
    : null;

  const avgDayGain = Number.isFinite(outcomes?.avg_t0_o2c) ? Number(outcomes?.avg_t0_o2c) : 0;
  const avgT1 = Number.isFinite(outcomes?.avg_t1_close) ? Number(outcomes?.avg_t1_close) : 0;
  const meatRate = Number.isFinite(outcomes?.big_meat_rate) ? Number(outcomes?.big_meat_rate) : 0;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-app">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail px-3 py-2">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Sunrise className="h-4 w-4 text-gold" />
          <span className="font-bold text-ink1">09:25 早盘竞价战法矩阵</span>

          <div className="flex items-center gap-1 rounded border border-hairline bg-panel px-2 py-0.5">
            <Calendar className="h-3 w-3 text-optic" />
            <select
              aria-label="历史竞价日期回放"
              value={selectedDate || matrix?.trade_date || ""}
              onChange={(e) => {
                const v = e.target.value;
                setAllMarketCount(0);
                setSelectedDate(v === latestDate ? "" : v);
              }}
              className="font-mono-num bg-transparent text-[11px] font-semibold text-ink1 focus:outline-none"
            >
              {availableDates.length === 0 ? (
                <option value={matrix?.trade_date || ""}>{matrix?.trade_date || "最新交易日"}</option>
              ) : (
                availableDates.map((d) => (
                  <option key={d.trade_date} value={d.trade_date} className="bg-panel text-ink1">
                    {d.trade_date}
                    {d.emotion_label ? ` · ${d.emotion_label}` : ""}
                    {d.top_sector_name ? ` · ${d.top_sector_name}` : ""}
                  </option>
                ))
              )}
            </select>
          </div>

          {isReplay && (
            <button
              type="button"
              onClick={() => setSelectedDate("")}
              className="flex items-center gap-1 rounded border border-optic/50 bg-optic/15 px-2 py-0.5 text-[10.5px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
            >
              <RotateCcw className="h-3 w-3" />
              回到最新
            </button>
          )}

          <span
            className={`rounded border px-2 py-0.5 text-[10.5px] font-semibold ${
              isReplay
                ? "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn"
                : matrix?.phase === "CANCELABLE_0915_0920"
                  ? "border-down/50 bg-down/15 text-down"
                  : matrix?.phase === "FROZEN_0925"
                    ? "border-up/45 bg-up/15 text-up"
                    : "border-gold/45 bg-gold/15 text-gold"
            }`}
          >
            {matrix?.phase_label || "加载盘口阶段中..."}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <div className="font-mono-num hidden items-center gap-2.5 rounded border border-hairline bg-panel px-2.5 py-0.5 xl:flex">
            <span className="text-ink2">
              近30日 <b className="text-ink1">{outcomes?.total ?? 0}</b> 笔
            </span>
            <span className="text-ink2">
              大肉率 <b className="text-gold">{meatRate.toFixed(1)}%</b>
            </span>
            <span className="text-ink2">
              开收{" "}
              <b className={avgDayGain >= 0 ? "text-up" : "text-down"}>
                {avgDayGain >= 0 ? "+" : ""}
                {avgDayGain.toFixed(2)}%
              </b>
            </span>
            <span className="text-ink2">
              次日{" "}
              <b className={avgT1 >= 0 ? "text-up" : "text-down"}>
                {avgT1 >= 0 ? "+" : ""}
                {avgT1.toFixed(2)}%
              </b>
            </span>
          </div>

          <button
            type="button"
            disabled={loading}
            onClick={() => void fetchMatrix(strategyFilter, selectedDate, selectedSector)}
            className="flex items-center gap-1 rounded border border-hairline bg-panel px-2 py-1 text-ink1 hover:border-optic/60"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>

          {authUser?.role === "admin" && !isReplay && (
            <button
              type="button"
              disabled={runningManual}
              onClick={() => void handleManualRun()}
              className="flex items-center gap-1 rounded bg-gold px-2 py-1 font-semibold text-slate-950 hover:opacity-90 disabled:opacity-50"
            >
              <Play className="h-3 w-3" />
              {runningManual ? "重算中..." : "手动定格"}
            </button>
          )}
        </div>
      </div>

      {loading && !matrix ? (
        <div className="p-4">
          <TableRowsSkeleton rows={8} cols={6} />
        </div>
      ) : (
        <>
          <AuctionWindVaneStrip
            bellwethers={matrix?.locked_limit_bellwethers ?? []}
            nuclearWarnings={matrix?.nuclear_warnings ?? []}
            overheatWarnings={matrix?.overheat_warnings ?? []}
            onSelectStock={onSelectStock}
          />

          <div className="flex min-h-0 flex-1 flex-col overflow-hidden lg:flex-row">
            <AuctionSectorBoard
              sectors={matrix?.sector_board ?? []}
              selectedSector={selectedSector}
              allCandidateCount={allMarketCount || (matrix?.strategy_counts?.all ?? 0)}
              onSelectSector={setSelectedSector}
            />

            <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-app">
              {selectedSector && (
                <AuctionSectorDiagnosisBar
                  key={selectedSector}
                  sector={activeSectorObj}
                  fallbackName={activeSectorName || selectedSector}
                  sectorHistory={sectorHistory}
                  sectorHistoryLoading={sectorHistoryLoading}
                  onClearSector={() => setSelectedSector(null)}
                />
              )}
              <AuctionCandidateCards
                strategyFilter={strategyFilter}
                onChangeStrategyFilter={setStrategyFilter}
                selectedSectorName={activeSectorName}
                onClearSector={() => setSelectedSector(null)}
                strategyCounts={matrix?.strategy_counts ?? {}}
                candidates={matrix?.candidates ?? []}
                tradeDate={matrix?.trade_date ?? ""}
                isHistoricalReplay={isReplay}
                onSelectStock={onSelectStock}
                onAddToPool={onAddToPool}
              />
            </section>
          </div>
        </>
      )}
    </div>
  );
}
