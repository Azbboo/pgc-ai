"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { BookOpen, Lock, MessageSquareText, RefreshCw, Trash2 } from "lucide-react";
import type { ApiUsPortfolioGreeks, ApiUsPositionItem } from "@pgc-ai/api-contract";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { ApiError } from "@/lib/httpClient";
import { usApi } from "@/lib/usApi";
import { fmtGreek, fmtSignedUsd, fmtUsd } from "@/lib/usOptionsHelpers";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { type PositionDialogMode, UsPositionCloseDialog } from "./UsPositionCloseDialog";

interface UsPositionLedgerPanelProps {
  refreshSignal: number;
}

const EMPTY_GREEKS: ApiUsPortfolioGreeks = {
  net_delta: 0,
  net_gamma: 0,
  net_theta: 0,
  net_vega: 0,
  total_unrealized_pnl: 0,
};

export function UsPositionLedgerPanel({ refreshSignal }: UsPositionLedgerPanelProps) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const clearAuth = useAuthStore((s) => s.clearAuth);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [positions, setPositions] = useState<ApiUsPositionItem[]>([]);
  const [portfolioGreeks, setPortfolioGreeks] = useState<ApiUsPortfolioGreeks>(EMPTY_GREEKS);
  const [loading, setLoading] = useState(false);
  const [statusTab, setStatusTab] = useState<"OPEN" | "CLOSED">("OPEN");

  const [dialogMode, setDialogMode] = useState<PositionDialogMode>(null);
  const [activePosition, setActivePosition] = useState<ApiUsPositionItem | null>(null);

  const loadLedger = useCallback(async () => {
    if (!accessToken) {
      setPositions([]);
      setPortfolioGreeks(EMPTY_GREEKS);
      return;
    }
    setLoading(true);
    try {
      const res = await usApi.listPositions(accessToken);
      setPositions(res.positions ?? []);
      setPortfolioGreeks(res.portfolio_greeks ?? EMPTY_GREEKS);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearAuth();
        setPositions([]);
        setPortfolioGreeks(EMPTY_GREEKS);
      } else {
        pushToast({
          title: "模拟账本刷新失败",
          description: err instanceof Error ? err.message : undefined,
          tone: "warn",
        });
      }
    } finally {
      setLoading(false);
    }
  }, [accessToken, clearAuth, pushToast]);

  useEffect(() => {
    void loadLedger();
  }, [loadLedger, refreshSignal]);

  const openCount = useMemo(
    () => positions.filter((p) => p.status === "OPEN").length,
    [positions]
  );
  const closedCount = useMemo(
    () => positions.filter((p) => p.status === "CLOSED").length,
    [positions]
  );

  const visiblePositions = useMemo(
    () => positions.filter((p) => p.status === statusTab),
    [positions, statusTab]
  );

  const handleUnauthorized = (reason: string) => {
    clearAuth();
    redirectToLogin(reason);
  };

  const totalUnrealized = portfolioGreeks.total_unrealized_pnl ?? 0;

  return (
    <div className="panel-card flex h-full min-h-0 flex-col overflow-hidden p-2.5 text-xs">
      {/* Header */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-hairline pb-2">
        <div className="flex items-center gap-1.5">
          <BookOpen className="h-3.5 w-3.5 text-gold" />
          <span className="font-bold text-ink1">模拟与记录账本</span>
          <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
            一期仅模拟记录，不对接券商实盘下单
          </span>
        </div>
        {accessToken && (
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadLedger()}
            title="刷新持仓与组合风控敞口"
            className="rounded border border-hairline bg-subtle p-1 text-ink2 hover:border-optic hover:text-ink1 disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
          </button>
        )}
      </div>

      {/* Portfolio Aggregate Greeks Strip */}
      <div className="mt-2 grid shrink-0 grid-cols-5 gap-1.5 rounded-md border border-hairline bg-subtle/50 px-2 py-1.5 text-[10.5px]">
        <div>
          <div className="text-ink2">总浮动盈亏</div>
          <div
            className={`font-mono-num font-bold ${
              totalUnrealized >= 0 ? "text-up" : "text-down"
            }`}
          >
            {fmtSignedUsd(totalUnrealized)}
          </div>
        </div>
        <div>
          <div className="text-ink2">
            净 <OptionTermTooltip term="Delta" />
          </div>
          <div className="font-mono-num font-semibold text-ink1">
            {fmtGreek(portfolioGreeks.net_delta, 2)}
          </div>
        </div>
        <div>
          <div className="text-ink2">
            净 <OptionTermTooltip term="Gamma" />
          </div>
          <div className="font-mono-num font-semibold text-ink1">
            {fmtGreek(portfolioGreeks.net_gamma, 3)}
          </div>
        </div>
        <div>
          <div className="text-ink2">
            净 <OptionTermTooltip term="Theta" />
          </div>
          <div className="font-mono-num font-semibold text-gold">
            {fmtGreek(portfolioGreeks.net_theta, 2)}
          </div>
        </div>
        <div>
          <div className="text-ink2">
            净 <OptionTermTooltip term="Vega" />
          </div>
          <div className="font-mono-num font-semibold text-optic">
            {fmtGreek(portfolioGreeks.net_vega, 2)}
          </div>
        </div>
      </div>

      {/* Guest Read-Only Isolation Banner */}
      {!accessToken ? (
        <div className="mt-3 flex flex-1 flex-col items-center justify-center rounded-lg border border-dashed border-hairline bg-subtle/30 p-4 text-center">
          <Lock className="h-6 w-6 text-gold" />
          <div className="mt-2 text-xs font-bold text-ink1">访客模式：账本写操作已只读隔离</div>
          <p className="mt-1 max-w-xs text-[11px] text-ink2">
            您可自由使用左侧盈亏沙盘推演；登录后可一键记入模拟账本、跟踪组合净敞口并记录平仓复盘。
          </p>
          <button
            type="button"
            onClick={() => redirectToLogin("登录后可开启个人美股期权模拟账本与持仓复盘")}
            className="mt-3 rounded-md bg-optic px-3.5 py-1.5 text-xs font-bold text-slate-950 hover:opacity-90"
          >
            登录开启模拟账本
          </button>
        </div>
      ) : (
        <>
          {/* OPEN / CLOSED Tabs */}
          <div className="mt-2 flex shrink-0 items-center gap-1 rounded border border-hairline bg-subtle/60 p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setStatusTab("OPEN")}
              className={`flex-1 rounded py-1 font-semibold transition-colors ${
                statusTab === "OPEN" ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              持仓中 ({openCount})
            </button>
            <button
              type="button"
              onClick={() => setStatusTab("CLOSED")}
              className={`flex-1 rounded py-1 font-semibold transition-colors ${
                statusTab === "CLOSED" ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              已完结 ({closedCount})
            </button>
          </div>

          {/* Position Rows */}
          <div className="mt-2 min-h-0 flex-1 space-y-1.5 overflow-y-auto pr-0.5">
            {loading && visiblePositions.length === 0 ? (
              <div className="space-y-1.5">
                {Array.from({ length: 4 }).map((_, i) => (
                  <div key={i} className="pgc-skeleton h-16 w-full" />
                ))}
              </div>
            ) : visiblePositions.length === 0 ? (
              <div className="rounded-lg border border-dashed border-hairline py-8 text-center text-[11px] text-ink2">
                {statusTab === "OPEN"
                  ? "暂无持仓中记录，点击上方「记入模拟账本」即可保存当前策略腿"
                  : "暂无已完结复盘记录"}
              </div>
            ) : (
              visiblePositions.map((pos) => {
                const isClosed = pos.status === "CLOSED";
                const pnlVal = isClosed
                  ? pos.realized_pnl ?? 0
                  : pos.unrealized_pnl ?? 0;
                const priceRef = isClosed
                  ? pos.exit_price ?? pos.close_price
                  : pos.mark_price;
                return (
                  <div
                    key={pos.position_id}
                    className="rounded-lg border border-hairline bg-subtle/40 px-2.5 py-2 text-[11px]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                            pos.side === "BUY" ? "bg-up/15 text-up" : "bg-down/15 text-down"
                          }`}
                        >
                          {pos.side === "BUY" ? "买入" : "卖出"}
                        </span>
                        <span className="font-mono-num font-bold text-ink1">
                          {pos.underlying} {pos.strike}
                          {pos.option_type === "call" ? "C" : "P"}
                        </span>
                        <span className="font-mono-num text-[10px] text-ink2">
                          {pos.expiration} · {pos.contracts}张
                        </span>
                      </div>
                      <span
                        className={`font-mono-num font-bold ${
                          pnlVal >= 0 ? "text-up" : "text-down"
                        }`}
                      >
                        {fmtSignedUsd(pnlVal)}
                      </span>
                    </div>

                    <div className="font-mono-num mt-1 flex flex-wrap items-center justify-between gap-2 text-[10px] text-ink2">
                      <span>
                        开仓 {fmtUsd(pos.entry_price)} →{" "}
                        {isClosed ? "平仓" : "现价"} {fmtUsd(priceRef)}
                        {!isClosed && (
                          <span className="ml-2">
                            Delta {fmtGreek(pos.delta, 2)} · Theta {fmtGreek(pos.theta, 2)}
                          </span>
                        )}
                      </span>

                      <div className="flex items-center gap-1">
                        {!isClosed && (
                          <button
                            type="button"
                            onClick={() => {
                              setActivePosition(pos);
                              setDialogMode("close");
                            }}
                            className="rounded border border-optic/50 bg-optic/10 px-1.5 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                          >
                            平仓
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setActivePosition(pos);
                            setDialogMode("review");
                          }}
                          title="编辑复盘备注"
                          className="inline-flex items-center gap-0.5 rounded border border-hairline bg-panel px-1.5 py-0.5 text-[10px] text-ink2 hover:border-gold hover:text-gold"
                        >
                          <MessageSquareText className="h-2.5 w-2.5" />
                          复盘
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setActivePosition(pos);
                            setDialogMode("delete");
                          }}
                          title="删除记录"
                          className="rounded border border-hairline bg-panel p-0.5 text-ink2 hover:border-up hover:text-up"
                        >
                          <Trash2 className="h-2.5 w-2.5" />
                        </button>
                      </div>
                    </div>

                    {pos.review_note && (
                      <div className="mt-1 rounded bg-panel/70 px-2 py-1 text-[10px] text-ink2">
                        复盘：{pos.review_note}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </>
      )}

      <UsPositionCloseDialog
        mode={dialogMode}
        position={activePosition}
        accessToken={accessToken}
        onCloseDialog={() => {
          setDialogMode(null);
          setActivePosition(null);
        }}
        onSuccess={loadLedger}
        onUnauthorized={handleUnauthorized}
      />
    </div>
  );
}
