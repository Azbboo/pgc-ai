"use client";

import { activePoolItem, hasPoolLevels, poolLevels } from "@/lib/researchPoolLevels";
import { useState } from "react";
import { PlanEntryStrip } from "@/components/trade/PlanEntries";
import { usePlans } from "@/components/trade/usePlans";
import { BellPlus, CheckCircle2, FolderPlus, LineChart, RefreshCw, ShieldCheck, Sparkles, Star, XCircle } from "lucide-react";
import { PriceRulerBar } from "@/components/shared/PriceRulerBar";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { RemoveObservation } from "./RemoveObservation";
import { PendingPoolItem } from "./PendingPoolItem";
import { useTerminalStore, type QuickViewQueueContext } from "@/stores/useTerminalStore";
import type { ResearchPoolItem, StockContextMenuState } from "@/types/terminal";
import { gradeBadgeClass } from "./ScreenerResultsTable";

interface ResearchPoolSidebarProps {
  researchPool: ResearchPoolItem[];
  positionCapPct: number | null;
  auditingPool: boolean;
  reanalyzing: boolean;
  onAuditPool: () => void;
  onReanalyze: () => void;
  onInspectStock: (item: ResearchPoolItem, queue: QuickViewQueueContext) => void;
  onUpdatePlannedPct: (item: ResearchPoolItem, pct: number) => void;
  onSyncWatchAndAlerts: (item: ResearchPoolItem) => void;
  onTransitionPool?: (
    item: ResearchPoolItem,
    action: "CONFIRM_ENTRY" | "MARK_EXITED" | "ELIMINATE" | "RESET_WATCH",
    entry?: { price: number; alert: boolean }
  ) => Promise<boolean>;
  onDeletePool: (item: ResearchPoolItem) => Promise<boolean>;
  onOpenContextMenu: (ctx: StockContextMenuState) => void;
}

function lifecycleBadgeClass(stage?: string): string {
  switch (stage) {
    case "TRIGGERED":
      return "border-up/60 bg-up/15 text-up";
    case "HOLDING":
      return "border-gold/60 bg-gold/15 text-gold";
    case "EXITED":
      return "border-optic/50 bg-optic/10 text-optic";
    case "ELIMINATED":
      return "border-hairline bg-subtle text-ink2";
    default:
      return "border-optic/40 bg-optic/10 text-optic";
  }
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
  onTransitionPool,
  onDeletePool,
  onOpenContextMenu,
}: ResearchPoolSidebarProps) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const [showArchivedStages, setShowArchivedStages] = useState(false);
  const [entryId, setEntryId] = useState("");
  const [savingEntry, setSavingEntry] = useState(false);

  const archivedCount = researchPool.filter((x) => x.lifecycle_stage === "ELIMINATED" || x.lifecycle_stage === "EXITED").length;
  const visiblePool = showArchivedStages
    ? researchPool
    : researchPool.filter((x) => x.lifecycle_stage !== "ELIMINATED" && x.lifecycle_stage !== "EXITED");
  const active = visiblePool.filter(activePoolItem);
  const entries = usePlans(false, active.length > 0, true);
  const sCount = active.filter((x) => x.ai_grade === "S").length;
  const aCount = active.filter((x) => x.ai_grade === "A").length;
  const pendingAiCount = visiblePool.filter((x) => x.plan_status === "AI_PENDING").length;
  const totalPlannedPct = active.reduce((acc, x) => acc + (x.planned_pct ?? 0), 0);

  if (hidden)
    return (
      <aside
        id="screen-pool"
        className="pgc-surface flex w-full shrink-0 items-center justify-center border-hairline bg-rail p-6 text-xs text-ink2 lg:w-[365px] xl:w-[392px]"
      >
        隐私模式已隐藏个人作战计划
      </aside>
    );

  return (
    <aside
      id="screen-pool"
      className="pgc-surface flex w-full shrink-0 flex-col border-t border-hairline bg-rail lg:w-[365px] lg:border-t-0 xl:w-[392px]"
    >
      <div className="flex flex-wrap items-center justify-between gap-1 bg-panel px-3.5 py-2.5">
        <div>
          <div className="flex items-center gap-1.5 text-xs font-bold text-ink1">
            <Sparkles className="h-3.5 w-3.5 text-optic" />
            <span>明日作战池</span>
          </div>
          <div className="font-mono-num tabular-nums mt-0.5 flex flex-wrap items-center gap-2 text-[10px] text-ink2">
            <span>活跃 {active.length} 只</span>
            <span className="text-up">重点 {sCount}</span>
            <span className="text-optic">关注 {aCount}</span>
            {pendingAiCount > 0 && <span className="text-gold">待核对 {pendingAiCount}</span>}
            <span className={positionCapPct != null && totalPlannedPct > positionCapPct ? "font-bold text-gold" : ""}>
              计划总仓 {totalPlannedPct}%
            </span>
            {archivedCount > 0 && (
              <button
                type="button"
                onClick={() => setShowArchivedStages((v) => !v)}
                className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:text-ink1"
              >
                {showArchivedStages ? `隐藏了结/淘汰(${archivedCount})` : `看已了结/淘汰(${archivedCount})`}
              </button>
            )}
          </div>
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          <button
            type="button"
            disabled={auditingPool || active.length === 0}
            onClick={onAuditPool}
            title="按最新收盘价回填作战标的次日真实表现"
            className="rounded border border-gold/45 bg-gold/10 px-2 py-1 text-[10.5px] font-semibold text-gold hover:bg-gold hover:text-[var(--gold-ink)] disabled:opacity-40"
          >
            {auditingPool ? "验真中" : "次日验真"}
          </button>
          <button
            type="button"
            disabled={reanalyzing || active.length === 0}
            onClick={onReanalyze}
            className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] text-ink1 hover:border-optic/60 disabled:opacity-40"
          >
            <RefreshCw className={`h-3 w-3 ${reanalyzing ? "animate-spin" : ""}`} />
            重评
          </button>
        </div>
      </div>

      <div className="flex-1 space-y-2.5 overflow-y-auto p-3">
        {visiblePool.length === 0 ? (
          <div className="rounded-lg border border-dashed border-hairline bg-panel/60 px-4 py-10 text-center text-xs text-ink2">
            <FolderPlus className="mx-auto mb-2 h-6 w-6 text-optic/70" />
            <div className="font-semibold text-ink1">{researchPool.length > 0 ? "当前无活跃观察/持仓标的" : "明日作战池还是空的"}</div>
            <p className="mt-1 text-[11px] leading-relaxed">从选股结果或个股研究中加入观察，再核对价位、计划比例和提醒。</p>
          </div>
        ) : (
          visiblePool.map((item) => {
            const poolQueue: QuickViewQueueContext = {
              title: "统一明日作战池",
              items: visiblePool.map((x) => ({
                symbol: x.symbol,
                name: x.name,
                tag: x.ai_summary.grade_label || x.ai_grade,
              })),
            };
            if (item.plan_status === "AI_PENDING")
              return (
                <PendingPoolItem
                  item={item}
                  key={item.agent_pick_id || item.pool_id}
                  inspect={() => onInspectStock(item, poolQueue)}
                />
              );
            const ready = hasPoolLevels(item);
            const levels = poolLevels(item);
            const hasAudit = item.audit_t1_close_pct !== null && item.audit_t1_close_pct !== undefined;
            const stage = item.lifecycle_stage || "WATCHING";
            const stageLabel = item.lifecycle_label || "观察等买点";
            const isArchivedStage = stage === "EXITED" || stage === "ELIMINATED";
            return (
              <div
                key={item.pool_id}
                onContextMenu={(e) => {
                  e.preventDefault();
                  onOpenContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
                }}
                className="space-y-2 rounded-[var(--desk-round)] border border-hairline bg-panel p-3 text-xs"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${gradeBadgeClass(item.ai_grade)}`}>
                        {item.ai_summary.grade_label || item.ai_grade}
                      </span>
                      <button
                        type="button"
                        data-preview-symbol={item.symbol}
                        data-stock-name={item.name}
                        onClick={() => onInspectStock(item, poolQueue)}
                        className="text-sm font-bold text-ink1 hover:text-optic"
                      >
                        {item.name}
                      </button>
                      <span className="font-mono-num tabular-nums text-[10px] text-ink2">{item.code}</span>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-1 text-[10px]">
                      <span className={`rounded border px-1.5 py-0.5 font-semibold ${lifecycleBadgeClass(stage)}`}>
                        {stageLabel}
                        {stage === "WATCHING" && (item.watch_days ?? 0) > 0 ? `·第${item.watch_days}日` : ""}
                      </span>
                      {ready && item.entry_mode_label && (
                        <span className="rounded bg-subtle px-1.5 py-0.5 text-ink2">{item.entry_mode_label}</span>
                      )}
                      <span className="rounded bg-subtle px-1.5 py-0.5 text-ink1">{item.pattern_label}</span>
                      <span className="rounded bg-subtle px-1.5 py-0.5 text-ink2">{item.source_tag}</span>
                      {item.alerts_mounted && (
                        <span className="rounded bg-optic/15 px-1.5 py-0.5 font-semibold text-optic">已挂盯盘</span>
                      )}
                    </div>
                  </div>
                  <div className="font-mono-num tabular-nums shrink-0 text-right">
                    <div className="text-sm font-bold text-ink1">{fmtPrice(item.ai_summary.price)}</div>
                    <div
                      className={
                        item.ai_summary.pct_chg == null
                          ? "text-ink2"
                          : item.ai_summary.pct_chg >= 0
                            ? "text-[11px] text-up"
                            : "text-[11px] text-down"
                      }
                    >
                      {fmtPct(item.ai_summary.pct_chg)}
                    </div>
                  </div>
                </div>

                {item.ai_summary.trade_date && (
                  <div className="text-[11px] text-ink2">
                    行情截至 <span className="font-mono-num tabular-nums">{item.ai_summary.trade_date}</span>
                  </div>
                )}
                {ready && levels && (
                  <PriceRulerBar
                    priceLabel="快照"
                    poolId={item.pool_id}
                    basis={item.tp1_price && item.trailing_stop ? "防守使用结构防守价，目标使用分批止盈的第一目标。" : undefined}
                    symbol={levels.canTrack ? item.symbol : undefined}
                    name={item.name}
                    price={item.ai_summary.price}
                    stopPrice={levels.stop}
                    strikeLow={item.strike_low}
                    strikeHigh={item.strike_high}
                    targetPrice={levels.target}
                    ma5={item.ma5 ?? item.ai_summary.ma5 ?? undefined}
                    ma10={item.ma10 ?? item.ai_summary.ma10 ?? undefined}
                    peakChip={item.peak_chip ?? item.ai_summary.peak_chip ?? undefined}
                  />
                )}

                {(item.entry_price != null || item.ai_summary.v3_gate) && (
                  <div className="flex flex-wrap items-center gap-2 text-[11px] text-ink2">
                    <ShieldCheck size={13} className="text-optic" />
                    {item.entry_price != null && (
                      <span>
                        入场价 <b className="font-mono-num tabular-nums text-ink1">{fmtPrice(item.entry_price)}</b>
                      </span>
                    )}
                    {item.ai_summary.v3_gate?.checks?.length ? (
                      <details className="min-w-0 flex-1">
                        <summary className="cursor-pointer hover:text-ink1">
                          观察条件符合{" "}
                          <span className="font-mono-num tabular-nums">
                            {item.ai_summary.v3_gate.checks.filter((x) => x.ok).length} / {item.ai_summary.v3_gate.checks.length}
                          </span>
                        </summary>
                        <ul className="mt-1 grid gap-1">
                          {item.ai_summary.v3_gate.checks.map((check) => (
                            <li key={check.label}>
                              <span className={check.ok ? "text-optic" : "text-gold"}>{check.ok ? "符合" : "待核对"}</span>　
                              {check.detail}
                            </li>
                          ))}
                        </ul>
                      </details>
                    ) : null}
                  </div>
                )}

                {item.exit_reason && (
                  <div className="rounded border border-gold/30 bg-gold/10 px-2 py-1 text-[10.5px] text-gold">{item.exit_reason}</div>
                )}

                {hasAudit && (
                  <div
                    className={`flex items-center justify-between rounded border px-2 py-1 text-[10.5px] ${
                      (item.audit_t1_close_pct ?? 0) >= 0 ? "border-up/35 bg-up/10 text-up" : "border-down/35 bg-down/10 text-down"
                    }`}
                  >
                    <span className="truncate font-medium">{item.audit_note || "次日实盘已验真"}</span>
                    <span className="font-mono-num tabular-nums ml-2 shrink-0 font-bold">次日 {fmtPct(item.audit_t1_close_pct ?? 0)}</span>
                  </div>
                )}

                <p className="rounded bg-subtle/80 p-2 text-[11px] leading-relaxed text-ink1">{item.ai_summary.why_watch}</p>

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

                {!isArchivedStage && (
                  <div
                    role="group"
                    aria-label={item.name + "计划仓位"}
                    className="flex flex-wrap items-center gap-1.5 py-1 text-[11px]"
                  >
                    <span className="mr-auto text-ink2">计划仓位</span>
                    {[...new Set([0, 5, 10, 15, 20, 30, item.planned_pct ?? 0])]
                      .sort((a, b) => a - b)
                      .map((p) => (
                        <button
                          key={p}
                          type="button"
                          aria-pressed={(item.planned_pct ?? 0) === p}
                          onClick={() => {
                            if (item.planned_pct !== p) onUpdatePlannedPct(item, p);
                          }}
                          className="font-mono-num tabular-nums min-h-7 min-w-8 rounded-lg px-1 text-ink2 hover:bg-subtle hover:text-ink1 aria-pressed:bg-optic/15 aria-pressed:font-semibold aria-pressed:text-optic max-sm:min-h-10"
                        >
                          {p}%
                        </button>
                      ))}
                  </div>
                )}

                {!isArchivedStage && (
                  <PlanEntryStrip
                    query={entries}
                    id={"pool:" + item.pool_id}
                    symbol={item.symbol}
                    label={stage === "HOLDING" ? "记成交" : "确认入场 · 记成交"}
                  />
                )}
                <div className="flex items-end gap-1 pt-1 text-[11px]">
                  <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5 [&>button]:min-h-7 [&>button]:rounded-lg [&>a]:rounded-lg [&>a]:content-center max-sm:[&>button]:min-h-10 max-sm:[&>a]:min-h-10">
                    <button
                      type="button"
                      data-preview-symbol={item.symbol}
                      data-stock-name={item.name}
                      onClick={() => onInspectStock(item, poolQueue)}
                      className="flex items-center gap-1 rounded bg-subtle px-2 py-1 text-ink1 hover:text-optic"
                    >
                      <LineChart className="h-3 w-3" />
                      {ready ? "带线看K线" : "查看K线"}
                    </button>
                    <button
                      type="button"
                      disabled={!levels?.canTrack}
                      onClick={() => onSyncWatchAndAlerts(item)}
                      className="flex items-center gap-1 rounded bg-optic/15 px-2 py-1 font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                    >
                      <BellPlus className="h-3 w-3" />
                      <Star className="h-3 w-3" />
                      {levels?.canTrack
                        ? "同步看盘并提醒"
                        : isArchivedStage
                          ? "已结束观察"
                          : ready
                            ? "核对防守价位"
                            : "待补齐提醒价位"}
                    </button>
                    {onTransitionPool && !isArchivedStage && stage !== "HOLDING" && (
                      <>
                        <button
                          type="button"
                          aria-expanded={entryId === item.pool_id}
                          onClick={() => setEntryId(entryId === item.pool_id ? "" : item.pool_id)}
                          className="rounded bg-up/15 px-2 py-1 font-semibold text-up hover:bg-up hover:text-white"
                        >
                          仅更新防守
                        </button>
                        <button
                          type="button"
                          onClick={() => onTransitionPool(item, "ELIMINATE")}
                          className="rounded bg-subtle px-2 py-1 text-ink2 hover:text-ink1"
                        >
                          观察淘汰
                        </button>
                      </>
                    )}
                    {onTransitionPool && stage === "HOLDING" && (
                      <button
                        type="button"
                        onClick={() => onTransitionPool(item, "MARK_EXITED")}
                        className="rounded bg-gold/15 px-2 py-1 font-semibold text-gold hover:bg-gold hover:text-[var(--gold-ink)]"
                      >
                        标记了结
                      </button>
                    )}
                    {onTransitionPool && isArchivedStage && (
                      <button
                        type="button"
                        onClick={() => onTransitionPool(item, "RESET_WATCH")}
                        className="rounded bg-subtle px-2 py-1 text-optic hover:bg-optic/15"
                      >
                        重新观察
                      </button>
                    )}
                  </div>
                  <RemoveObservation item={item} remove={onDeletePool} />
                </div>
                {entryId === item.pool_id && !isArchivedStage && stage !== "HOLDING" && onTransitionPool && (
                  <form
                    className="mt-2 space-y-2 rounded-md border border-hairline bg-subtle p-2.5 text-xs"
                    onSubmit={async (event) => {
                      event.preventDefault();
                      if (savingEntry) return;
                      const fields = new FormData(event.currentTarget);
                      const price = Number(fields.get("price"));
                      if (!Number.isFinite(price) || price <= 0) return;
                      setSavingEntry(true);
                      try {
                        const saved = await onTransitionPool(item, "CONFIRM_ENTRY", {
                          price,
                          alert: fields.has("defense"),
                        });
                        if (saved) setEntryId("");
                      } finally {
                        setSavingEntry(false);
                      }
                    }}
                  >
                    <p className="leading-5 text-ink2">仅更新研究计划。实际持仓请点「确认入场 · 记成交」单独录入。</p>
                    <label className="flex items-center gap-2">
                      实际入场价
                      <input
                        name="price"
                        type="number"
                        step="0.01"
                        min="0.01"
                        max="999999"
                        required
                        placeholder="手动输入"
                        inputMode="decimal"
                        className="font-mono-num tabular-nums min-w-0 flex-1 rounded border border-hairline bg-panel px-2 py-1.5"
                      />
                    </label>
                    <label className="flex items-center gap-2 text-ink2">
                      <input type="checkbox" name="defense" />
                      同时添加结构防守提醒
                    </label>
                    <div className="flex justify-end gap-2">
                      <button type="button" disabled={savingEntry} onClick={() => setEntryId("")} className="px-2 text-ink2">
                        取消
                      </button>
                      <button type="submit" disabled={savingEntry} className="rounded bg-optic/15 px-2 py-1.5 text-optic">
                        确认更新计划
                      </button>
                    </div>
                  </form>
                )}
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}
