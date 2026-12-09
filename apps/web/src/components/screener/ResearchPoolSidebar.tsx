"use client";

import {
  BellPlus,
  CheckCircle2,
  FolderPlus,
  LineChart,
  RefreshCw,
  Sparkles,
  Star,
  Trash2,
  XCircle,
} from "lucide-react";
import { PriceRulerBar } from "@/components/shared/PriceRulerBar";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { useAuthStore, useTerminalStore, type QuickViewQueueContext } from "@/stores/useTerminalStore";
import type { ResearchPoolItem, StockContextMenuState } from "@/types/terminal";
import { gradeBadgeClass } from "./ScreenerResultsTable";

interface ResearchPoolSidebarProps {
  researchPool: ResearchPoolItem[];
  positionCapPct: number;
  auditingPool: boolean;
  reanalyzing: boolean;
  onAuditPool: () => void;
  onReanalyze: () => void;
  onInspectStock: (item: ResearchPoolItem, queue: QuickViewQueueContext) => void;
  onUpdatePlannedPct: (item: ResearchPoolItem, pct: number) => void;
  onSyncWatchAndAlerts: (item: ResearchPoolItem) => void;
  onDeletePool: (poolId: string, name: string) => void;
  onOpenContextMenu: (ctx: StockContextMenuState) => void;
}

export function ResearchPoolSidebar({
  researchPool,
  positionCapPct,
  auditingPool,
  reanalyzing,
  onAuditPool,
  onReanalyze,
  onInspectStock,
  onUpdatePlannedPct,
  onSyncWatchAndAlerts,
  onDeletePool,
  onOpenContextMenu,
}: ResearchPoolSidebarProps) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const sCount = researchPool.filter((x) => x.ai_grade === "S").length;
  const aCount = researchPool.filter((x) => x.ai_grade === "A").length;
  const pendingAiCount = researchPool.filter((x) => x.plan_status === "AI_PENDING").length;
  const totalPlannedPct = researchPool.reduce((acc, x) => acc + (x.planned_pct ?? 0), 0);

  const handleConfirmPending = async (item: ResearchPoolItem) => {
    if (!item.agent_pick_id) return;
    try {
      await tradingAgentApi.pickAction(item.agent_pick_id, { action: "CONFIRM_PENDING" }, accessToken);
      pushToast({ title: `已确认 ${item.name} 转入明日实战计划`, tone: "success" });
      onReanalyze();
    } catch (err) {
      pushToast({
        title: "确认待审标的失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    }
  };

  return (
    <aside className="flex w-full shrink-0 flex-col border-t border-hairline bg-rail lg:w-[365px] lg:border-l lg:border-t-0 xl:w-[392px]">
      <div className="flex items-center justify-between border-b border-hairline bg-panel px-3.5 py-2.5">
        <div>
          <div className="flex items-center gap-1.5 text-xs font-bold text-ink1">
            <Sparkles className="h-3.5 w-3.5 text-optic" />
            <span>统一明日作战池 · 买卖标尺与验真</span>
          </div>
          <div className="font-mono-num mt-0.5 flex items-center gap-2 text-[10px] text-ink2">
            <span>共 {researchPool.length} 只</span>
            <span className="text-up">S级 {sCount}</span>
            <span className="text-optic">A级 {aCount}</span>
            {pendingAiCount > 0 && <span className="text-gold">AI待审 {pendingAiCount}</span>}
            <span className={totalPlannedPct > positionCapPct ? "font-bold text-gold" : ""}>
              计划总仓 {totalPlannedPct}%
            </span>
          </div>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            disabled={auditingPool || researchPool.length === 0}
            onClick={onAuditPool}
            title="按最新收盘价回填作战标的次日真实表现"
            className="rounded border border-gold/45 bg-gold/10 px-2 py-1 text-[10.5px] font-semibold text-gold hover:bg-gold hover:text-slate-950 disabled:opacity-40"
          >
            {auditingPool ? "验真中" : "次日验真"}
          </button>
          <button
            type="button"
            disabled={reanalyzing || researchPool.length === 0}
            onClick={onReanalyze}
            className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] text-ink1 hover:border-optic/60 disabled:opacity-40"
          >
            <RefreshCw className={`h-3 w-3 ${reanalyzing ? "animate-spin" : ""}`} />
            重评
          </button>
        </div>
      </div>

      <div className="flex-1 space-y-2.5 overflow-y-auto p-3">
        {researchPool.length === 0 ? (
          <div className="rounded-lg border border-dashed border-hairline bg-panel/60 px-4 py-10 text-center text-xs text-ink2">
            <FolderPlus className="mx-auto mb-2 h-6 w-6 text-optic/70" />
            <div className="font-semibold text-ink1">明日作战池还是空的</div>
            <p className="mt-1 text-[11px] leading-relaxed">
              在左侧战略象限图、选股与竞价列表、题材风口或盘后复盘里点「+作战」，系统会自动计算低吸甜区、纪律止损与筹码位置标尺，次日直接同步到「实盘看盘」左侧并自动画线盯盘！
            </p>
          </div>
        ) : (
          researchPool.map((item) => {
            const poolQueue: QuickViewQueueContext = {
              title: "统一明日作战池",
              items: researchPool.map((x) => ({
                symbol: x.symbol,
                name: x.name,
                tag: x.ai_summary.grade_label || x.ai_grade,
              })),
            };
            const hasAudit =
              item.audit_t1_close_pct !== null && item.audit_t1_close_pct !== undefined;
            return (
              <div
                key={item.pool_id}
                onContextMenu={(e) => {
                  e.preventDefault();
                  onOpenContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
                }}
                className="panel-card space-y-2 p-3 text-xs"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${gradeBadgeClass(
                          item.ai_grade
                        )}`}
                      >
                        {item.ai_summary.grade_label || item.ai_grade}
                      </span>
                      <button
                        type="button"
                        onClick={() => onInspectStock(item, poolQueue)}
                        className="text-sm font-bold text-ink1 hover:text-optic"
                      >
                        {item.name}
                      </button>
                      <span className="font-mono-num text-[10px] text-ink2">{item.code}</span>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1 text-[10px]">
                      <span className="rounded bg-subtle px-1.5 py-0.5 text-ink1">{item.pattern_label}</span>
                      <span className="rounded bg-subtle px-1.5 py-0.5 text-ink2">{item.source_tag}</span>
                      {item.plan_status === "AI_PENDING" && (
                        <>
                          <span className="rounded border border-gold/50 bg-gold/15 px-1.5 py-0.5 font-semibold text-gold">
                            AI待审
                          </span>
                          {item.agent_pick_id && (
                            <button
                              type="button"
                              onClick={() => void handleConfirmPending(item)}
                              className="rounded bg-optic/15 px-1.5 py-0.5 font-semibold text-optic hover:bg-optic hover:text-slate-950"
                            >
                              确认入战
                            </button>
                          )}
                        </>
                      )}
                      {item.alerts_mounted && (
                        <span className="rounded bg-optic/15 px-1.5 py-0.5 font-semibold text-optic">已挂盯盘</span>
                      )}
                    </div>
                  </div>
                  <div className="font-mono-num shrink-0 text-right">
                    <div className="text-sm font-bold text-ink1">{fmtPrice(item.ai_summary.price)}</div>
                    <div className={item.ai_summary.pct_chg >= 0 ? "text-[11px] text-up" : "text-[11px] text-down"}>
                      {fmtPct(item.ai_summary.pct_chg)}
                    </div>
                  </div>
                </div>

                <PriceRulerBar
                  symbol={item.symbol}
                  name={item.name}
                  price={item.ai_summary.price}
                  stopPrice={item.stop_price}
                  strikeLow={item.strike_low}
                  strikeHigh={item.strike_high}
                  targetPrice={item.target_price}
                  ma5={item.ma5 ?? item.ai_summary.ma5}
                  ma10={item.ma10 ?? item.ai_summary.ma10}
                  peakChip={item.peak_chip ?? item.ai_summary.peak_chip}
                />

                {hasAudit && (
                  <div
                    className={`flex items-center justify-between rounded border px-2 py-1 text-[10.5px] ${
                      (item.audit_t1_close_pct ?? 0) >= 0
                        ? "border-up/35 bg-up/10 text-up"
                        : "border-down/35 bg-down/10 text-down"
                    }`}
                  >
                    <span className="truncate font-medium">{item.audit_note || "次日实盘已验真"}</span>
                    <span className="font-mono-num ml-2 shrink-0 font-bold">
                      T+1 {fmtPct(item.audit_t1_close_pct ?? 0)}
                    </span>
                  </div>
                )}

                <p className="rounded bg-subtle/80 p-2 text-[11px] leading-relaxed text-ink1">
                  {item.ai_summary.why_watch}
                </p>

                {item.ai_summary.key_points?.length > 0 && (
                  <div className="space-y-1">
                    {item.ai_summary.key_points.slice(0, 3).map((kp, idx) => (
                      <div key={idx} className="flex items-start gap-1.5 text-[10.5px]">
                        {kp.ok ? (
                          <CheckCircle2 className="mt-0.5 h-3 w-3 shrink-0 text-down" />
                        ) : (
                          <XCircle className="mt-0.5 h-3 w-3 shrink-0 text-up" />
                        )}
                        <div className="leading-snug text-ink2">
                          <b className="text-ink1">{kp.label}：</b>
                          {kp.detail}
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                <div className="flex items-center justify-between gap-2 text-[10.5px]">
                  <div className="flex items-center gap-1">
                    <span className="text-ink2">计划仓位</span>
                    {[10, 15, 20, 30].map((p) => (
                      <button
                        key={p}
                        type="button"
                        onClick={() => onUpdatePlannedPct(item, p)}
                        className={`font-mono-num rounded px-1.5 py-0.5 text-[10px] ${
                          (item.planned_pct ?? 15) === p
                            ? "bg-gold/25 font-bold text-gold"
                            : "bg-subtle text-ink2 hover:text-ink1"
                        }`}
                      >
                        {p}%
                      </button>
                    ))}
                  </div>
                  <span className="font-mono-num text-ink2">
                    盈亏比 <b className="text-ink1">{item.rr_ratio.toFixed(2)}:1</b>
                  </span>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-1 border-t border-hairline pt-2 text-[11px]">
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => onInspectStock(item, poolQueue)}
                      className="flex items-center gap-1 rounded bg-subtle px-2 py-1 text-ink1 hover:text-optic"
                    >
                      <LineChart className="h-3 w-3" />
                      带线看K线
                    </button>
                    <button
                      type="button"
                      onClick={() => onSyncWatchAndAlerts(item)}
                      className="flex items-center gap-1 rounded bg-optic/15 px-2 py-1 font-semibold text-optic hover:bg-optic hover:text-slate-950"
                    >
                      <BellPlus className="h-3 w-3" />
                      <Star className="h-3 w-3" />
                      同步看盘+挂提醒
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={() => onDeletePool(item.pool_id, item.name)}
                    title="移出作战池"
                    className="rounded p-1 text-ink2 hover:bg-subtle hover:text-up"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}
