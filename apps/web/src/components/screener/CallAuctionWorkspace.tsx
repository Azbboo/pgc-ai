"use client";

import { useCallback, useEffect, useState } from "react";
import { Play, RefreshCw, Sunrise } from "lucide-react";
import { TableRowsSkeleton } from "@/components/shared/SkeletonLoader";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  AuctionMatrixPayload,
  AuctionOutcomesSummary,
  AuctionStrategyFilter,
} from "@/types/callAuction";
import { AuctionCandidateCards } from "./AuctionCandidateCards";
import { AuctionSectorBoard } from "./AuctionSectorBoard";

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
  const [matrix, setMatrix] = useState<AuctionMatrixPayload | null>(null);
  const [outcomes, setOutcomes] = useState<AuctionOutcomesSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [runningManual, setRunningManual] = useState(false);

  const fetchMatrix = useCallback(async (strat: AuctionStrategyFilter, silent = false) => {
    if (!silent) setLoading(true);
    try {
      const [mtx, out] = await Promise.all([
        callAuctionApi.getAuctionMatrix({ strategy: strat, include_preview: true }),
        callAuctionApi.getAuctionOutcomes(30),
      ]);
      setMatrix(mtx);
      setOutcomes(out);
    } catch (err) {
      if (!silent) {
        pushToast({ title: "竞价矩阵加载失败", description: String(err), tone: "danger" });
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, [pushToast]);

  useEffect(() => {
    void fetchMatrix(strategyFilter);
  }, [fetchMatrix, strategyFilter]);

  useEffect(() => {
    if (matrix?.phase !== "PREVIEW_0920_0925") return;
    let alive = true;
    const timer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      callAuctionApi
        .getAuctionMatrix({ strategy: strategyFilter, include_preview: true })
        .then((res) => {
          if (alive) setMatrix(res);
        })
        .catch(() => {});
    }, 15_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [matrix?.phase, strategyFilter]);

  const handleManualRun = async () => {
    setRunningManual(true);
    try {
      await callAuctionApi.triggerManualAuctionRun({ is_frozen: true, run_dual_ai: true });
      await fetchMatrix(strategyFilter, true);
      pushToast({ title: "已完成今日 09:25 竞价定格重算", tone: "success" });
    } catch (err) {
      pushToast({ title: "手动触发竞价重算失败", description: String(err), tone: "danger" });
    } finally {
      setRunningManual(false);
    }
  };

  const avgO2c = Number.isFinite(outcomes?.avg_t0_o2c) ? Number(outcomes?.avg_t0_o2c) : 0;
  const avgT1 = Number.isFinite(outcomes?.avg_t1_close) ? Number(outcomes?.avg_t1_close) : 0;
  const meatRate = Number.isFinite(outcomes?.big_meat_rate) ? Number(outcomes?.big_meat_rate) : 0;

  return (
    <div className="flex-1 space-y-3 overflow-y-auto p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline bg-rail px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Sunrise className="h-4 w-4 text-gold" />
          <span className="font-bold text-ink1">
            {matrix?.trade_date || "最新交易日"} 早盘集合竞价战法矩阵
          </span>
          <span
            className={`rounded border px-2 py-0.5 text-[10.5px] font-semibold ${
              matrix?.phase === "CANCELABLE_0915_0920"
                ? "border-down/50 bg-down/15 text-down"
                : matrix?.is_frozen
                ? "border-up/45 bg-up/12 text-up"
                : "border-gold/45 bg-gold/12 text-gold"
            }`}
          >
            {matrix?.phase_label || "加载盘口阶段中..."}
          </span>
          <span className="rounded bg-panel px-2 py-0.5 text-[10.5px] text-ink2">
            当前视角：{matrix?.engine_mode === "大模型双通道" ? "双视角研判" : "量化规则视图"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <div className="font-mono-num hidden items-center gap-2.5 rounded border border-hairline bg-panel px-2.5 py-1 md:flex">
            <span className="text-ink2">
              近30日已验证 <b className="text-ink1">{outcomes?.total ?? 0}</b> 笔
            </span>
            <span className="text-ink2">
              大肉率 <b className="text-gold">{meatRate.toFixed(1)}%</b>
            </span>
            <span className="text-ink2">
              开盘至收盘 <b className={avgO2c >= 0 ? "text-up" : "text-down"}>{avgO2c >= 0 ? "+" : ""}{avgO2c.toFixed(2)}%</b>
            </span>
            <span className="text-ink2">
              次日收盘 <b className={avgT1 >= 0 ? "text-up" : "text-down"}>{avgT1 >= 0 ? "+" : ""}{avgT1.toFixed(2)}%</b>
            </span>
          </div>

          <button
            type="button"
            disabled={loading}
            onClick={() => void fetchMatrix(strategyFilter)}
            className="flex items-center gap-1 rounded border border-hairline bg-panel px-2.5 py-1 text-ink1 hover:border-optic/60"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            刷新竞价
          </button>

          {authUser?.role === "admin" && (
            <button
              type="button"
              disabled={runningManual}
              onClick={() => void handleManualRun()}
              className="flex items-center gap-1 rounded bg-gold px-2.5 py-1 font-semibold text-slate-950 hover:opacity-90 disabled:opacity-50"
            >
              <Play className="h-3 w-3" />
              {runningManual ? "定格重算中..." : "手动触发定格"}
            </button>
          )}
        </div>
      </div>

      {loading && !matrix ? (
        <TableRowsSkeleton rows={8} cols={5} />
      ) : (
        <>
          <AuctionSectorBoard
            sectors={matrix?.sector_board ?? []}
            nuclearWarnings={matrix?.nuclear_warnings ?? []}
            overheatWarnings={matrix?.overheat_warnings ?? []}
            bellwethers={matrix?.locked_limit_bellwethers ?? []}
            onSelectStock={onSelectStock}
          />
          <AuctionCandidateCards
            strategyFilter={strategyFilter}
            onChangeStrategyFilter={setStrategyFilter}
            strategyCounts={matrix?.strategy_counts ?? {}}
            candidates={matrix?.candidates ?? []}
            tradeDate={matrix?.trade_date ?? ""}
            onSelectStock={onSelectStock}
            onAddToPool={onAddToPool}
          />
        </>
      )}
    </div>
  );
}
