"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useUsDay } from "./useUsDay";
import { daysToExpiry, expiryText } from "./usSession";
import { BookOpen, Lock, MessageSquareText, RefreshCw, Trash2 } from "lucide-react";
import type { ApiUsPortfolioGreeks, ApiUsPositionItem } from "@pgc-ai/api-contract";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { ApiError } from "@/lib/httpClient";
import { usApi } from "@/lib/usApi";
import { fmtGreek, fmtSignedUsd, fmtUsd } from "@/lib/usOptionsHelpers";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { UsLedgerPrivacy } from "./UsLedgerPrivacy";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { type PositionDialogMode, UsPositionCloseDialog } from "./UsPositionCloseDialog";

interface UsPositionLedgerPanelProps {
  refreshSignal: number;
}

const EMPTY_GREEKS: ApiUsPortfolioGreeks = {};

export function UsPositionLedgerPanel(props: UsPositionLedgerPanelProps) {
  const hidden = useTerminalStore((s) => s.privacyMode);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  return hidden ? <UsLedgerPrivacy /> : <VisibleLedger key={owner} {...props} />;
}

function VisibleLedger({ refreshSignal }: UsPositionLedgerPanelProps) {
  const today = useUsDay();
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const open = useTerminalStore((s) => s.setActiveView);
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
    if (!accessToken || !owner) {
      setPositions([]);
      setPortfolioGreeks(EMPTY_GREEKS);
      return;
    }
    setLoading(true);
    try {
      const res = await usApi.listPositions(accessToken);
      const rows = res.positions ?? [];
      if (rows.some((row) => row.user_id !== owner)) {
        setPositions([]);
        setPortfolioGreeks(EMPTY_GREEKS);
        return;
      }
      setPositions(rows);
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
  }, [accessToken, clearAuth, pushToast, owner]);

  useEffect(() => {
    void loadLedger();
  }, [loadLedger, refreshSignal]);

  const openCount = useMemo(() => positions.filter((p) => p.status === "OPEN").length, [positions]);
  const closedCount = useMemo(() => positions.filter((p) => p.status === "CLOSED").length, [positions]);

  const visiblePositions = useMemo(
    () => positions.filter((p) => p.status === statusTab),
    [positions, statusTab]
  );

  const handleUnauthorized = (reason: string) => {
    clearAuth();
    redirectToLogin(reason);
  };

  const expired = positions.filter(
    (p) => p.status === "OPEN" && (daysToExpiry(p.expiration, today) ?? -1) < 0
  );
  const totalUnrealized = portfolioGreeks.total_unrealized_pnl;

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto p-3 text-xs">
      {/* Header */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-hairline pb-2">
        <div className="flex items-center gap-1.5">
          <BookOpen className="size-4 text-optic" />
          <span className="text-sm font-semibold text-ink1">模拟账本</span>
          <span className="text-xs text-ink2">仅记录，不下单</span>
        </div>
        {accessToken && (
          <button
            type="button"
            onClick={() => open("us_review")}
            className="ml-auto rounded-subtle bg-optic/10 px-2 py-1.5 text-optic hover:bg-optic/20"
          >
            组合复盘
          </button>
        )}
        {accessToken && (
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadLedger()}
            title="刷新持仓与组合风控敞口"
            className="rounded-subtle border border-hairline bg-subtle p-1 text-ink2 hover:border-optic hover:text-ink1 disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
          </button>
        )}
      </div>

      {/* Portfolio Aggregate Greeks Strip */}
      {accessToken && openCount > 0 && expired.length === 0 && portfolioGreeks.complete && (
        <div className="mt-2 grid shrink-0 grid-cols-3 gap-2 py-1.5 text-xs min-[1500px]:grid-cols-5 [&_.font-mono-num]:break-words">
          <div>
            <div className="text-ink2">估算浮盈亏</div>
            <div
              className={`font-mono-num font-bold ${
                totalUnrealized == null || !totalUnrealized
                  ? "text-ink2"
                  : totalUnrealized > 0
                    ? "text-up"
                    : "text-down"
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
      )}

      {accessToken && openCount > 0 && (
        <p className="py-1 text-[11px] text-ink2">
          {expired.length > 0
            ? `${expired.length} 腿已到期或日期待核。请手动结算，暂不汇总估值。`
            : "同一时刻且各腿估值和敏感度齐全才汇总。已估值 " +
              (portfolioGreeks.marked_count ?? 0) +
              "/" +
              openCount +
              " 腿。"}
        </p>
      )}
      {/* Guest Read-Only Isolation Banner */}
      {!accessToken ? (
        <div className="flex flex-1 flex-col items-center justify-center px-3 py-4 text-center">
          <span className="grid size-11 place-items-center rounded-full bg-subtle text-ink2">
            <Lock size={19} strokeWidth={1.6} />
          </span>
          <div className="mt-3 text-sm font-semibold text-ink1">登录后可记录模拟持仓</div>
          <p className="mt-1 max-w-xs text-xs leading-relaxed text-ink2">
            保存组合，跟踪浮动盈亏，复盘平仓结果。
          </p>
          <button
            type="button"
            onClick={() => redirectToLogin("登录后可开启个人美股期权模拟账本与持仓复盘")}
            className="mt-4 rounded-subtle bg-optic/10 px-4 py-2 text-xs font-semibold text-optic hover:bg-optic/20"
          >
            登录账户
          </button>
        </div>
      ) : (
        <>
          {/* OPEN / CLOSED Tabs */}
          <div className="mt-2 flex shrink-0 items-center gap-1 rounded-subtle border border-hairline bg-subtle/60 p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setStatusTab("OPEN")}
              className={`flex-1 rounded-subtle py-1 font-semibold transition-colors ${
                statusTab === "OPEN" ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              持仓中 ({openCount})
            </button>
            <button
              type="button"
              onClick={() => setStatusTab("CLOSED")}
              className={`flex-1 rounded-subtle py-1 font-semibold transition-colors ${
                statusTab === "CLOSED" ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              已完结 ({closedCount})
            </button>
          </div>

          {/* Position Rows */}
          <div className="mt-2 min-h-[115px] flex-1 space-y-1.5 overflow-y-auto pr-0.5">
            {loading && visiblePositions.length === 0 ? (
              <div className="space-y-1.5">
                {Array.from({ length: 4 }).map((_, i) => (
                  <div key={i} className="pgc-skeleton h-16 w-full" />
                ))}
              </div>
            ) : visiblePositions.length === 0 ? (
              <div className="rounded-subtle border border-dashed border-hairline py-8 text-center text-[11px] text-ink2">
                {statusTab === "OPEN"
                  ? "暂无持仓中记录"
                  : "暂无已完结复盘记录"}
              </div>
            ) : (
              visiblePositions.map((pos) => {
                const isClosed = pos.status === "CLOSED";
                const overdue = !isClosed && (daysToExpiry(pos.expiration, today) ?? -1) < 0;
                const pnlVal = isClosed
                  ? pos.realized_pnl
                  : overdue || pos.mark_price == null
                    ? null
                    : pos.unrealized_pnl;
                const priceRef = isClosed
                  ? (pos.exit_price ?? pos.close_price)
                  : overdue
                    ? null
                    : pos.mark_price;
                return (
                  <div
                    key={pos.position_id}
                    className="rounded-subtle border border-hairline bg-subtle/40 px-2.5 py-2 text-[11px]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <span
                          className={`rounded-subtle px-1.5 py-0.5 text-[10px] font-bold ${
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
                          pnlVal == null || !pnlVal ? "text-ink2" : pnlVal > 0 ? "text-up" : "text-down"
                        }`}
                      >
                        {overdue ? "待结算" : pnlVal == null ? "—" : fmtSignedUsd(pnlVal)}
                      </span>
                    </div>

                    <div className="font-mono-num mt-1 flex flex-wrap items-center justify-between gap-2 text-[10px] text-ink2">
                      <span>
                        开仓 {fmtUsd(pos.entry_price)} → {isClosed ? "平仓" : "估值"}{" "}
                        {priceRef == null ? "—" : fmtUsd(priceRef)}
                        {!isClosed && (
                          <span className="ml-2 text-gold">{expiryText(pos.expiration, today)}</span>
                        )}
                        {!isClosed && !overdue && pos.mark_price != null && (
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
                            className="rounded-subtle border border-optic/50 bg-optic/10 px-1.5 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                          >
                            {overdue ? "填写结算价" : "平仓"}
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setActivePosition(pos);
                            setDialogMode("review");
                          }}
                          title="编辑复盘备注"
                          className="inline-flex items-center gap-0.5 rounded-subtle border border-hairline bg-panel px-1.5 py-0.5 text-[10px] text-ink2 hover:border-gold hover:text-gold"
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
                          className="rounded-subtle border border-hairline bg-panel p-0.5 text-ink2 hover:border-up hover:text-up"
                        >
                          <Trash2 className="h-2.5 w-2.5" />
                        </button>
                      </div>
                    </div>

                    {!isClosed && (
                      <p className="mt-1 break-words text-ink2">
                        {pos.mark_reason ||
                          (pos.mark_delayed ? "延迟 · " : "") + (pos.mark_method || "报价待核")}
                        {pos.mark_stamp && (
                          <span className="font-mono-num ml-1">{pos.mark_stamp.replace("T", " ")}</span>
                        )}
                      </p>
                    )}
                    {pos.entry_note && (
                      <p className="mt-1 break-words text-[11px] leading-5 text-ink2">
                        开仓依据 · {pos.entry_note}
                      </p>
                    )}
                    {pos.review_note && pos.review_note !== pos.entry_note && (
                      <div className="mt-1 break-words rounded-subtle bg-panel/70 px-2 py-1 text-[11px] text-ink2">
                        复盘 · {pos.review_note}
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
