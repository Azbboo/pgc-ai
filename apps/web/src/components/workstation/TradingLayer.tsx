"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import Link from "next/link";
import * as Dialog from "@/components/shared/ControlledDialog";
import { X } from "lucide-react";
import type { IChartApi, ISeriesApi, Time } from "lightweight-charts";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { UniversalKlineBar } from "@/types/terminal";
import { recordPlanHref, type Plan } from "@/components/trade/journal";
import { FillsDialog } from "./FillsDialog";
import { TacticalBandsOverlay } from "./TacticalBandsOverlay";
import { TacticalCaliperHud } from "./TacticalCaliperHud";
import { useTacticalAlerts } from "./useTacticalAlerts";
import { dismissTactical, type TacticalLayerData } from "./useTacticalChart";
import {
  applyDragToLevels, buildDraftTactical, computeTacticalMetrics, draftToPlanTerms,
  positivePrice, roundedTacticalDraft, type TacticalSeed, type TacticalSpec,
} from "./tacticalModel";
import styles from "./TacticalLayer.module.css";
import { PlanButton, PlanDialog } from "@/components/trade/PlanDialog";
import { levelLabel, levels, planError, proposal, type Terms } from "@/components/trade/planModel";
import { ChartPriceDialog, type PricePick } from "./ChartPriceDialog";
import { ChartLevel, type Line } from "./ChartLevel";
import { amendLevel, fillGroups, spreadLabels } from "./chartPlanModel";

type Props = {
  candle: RefObject<ISeriesApi<"Candlestick"> | null>;
  chart: RefObject<IChartApi | null>;
  refresh: RefObject<(() => void) | null>;
  host: RefObject<HTMLDivElement | null>;
  symbol: string;
  bars: UniversalKlineBar[];
  livePrice: number | null;
  legendInset?: number;
  records: TacticalLayerData;
};
type Scene = {
  width: number;
  height: number;
  prices: Record<string, number>;
  marks: { x: number; day: string; y: number }[];
};
const empty: Scene = { width: 0, height: 0, prices: {}, marks: [] };

export function TradingLayer(props: Props) {
  const owner = useAuthStore((s) => s.accessToken ? s.authUser?.user_id : undefined);
  const draft = useTerminalStore((s) => s.chartPlan === "draft");
  const tacticalSeed = useTerminalStore((s) => s.tacticalSeed);
  const seed = draft && tacticalSeed?.symbol === props.symbol ? tacticalSeed : null;
  const visible = useTerminalStore((s) => !s.privacyMode && !s.hideSymbols && !s.hideResearch &&
    s.activeSymbol === props.symbol && s.klineAdjustMode === "none" && s.klinePeriod === "day");
  if (!visible || !props.bars.length || owner !== props.records.owner || (!draft && !owner)) return null;
  const key = (owner ?? "") + (draft ? ":draft:" + (seed?.id ?? "") : ":records");
  return <Records key={key} {...props} seed={seed} />;
}

function Records({ candle, chart, host, refresh, symbol, bars, livePrice, records, seed, legendInset = 0 }: Props & { seed: TacticalSeed | null }) {
  const { plans, journal, owner, chosen, candidates, expired, linked, source, pool, cost } = records;
  const alerts = useTacticalAlerts(symbol, records.stockName);
  const active = useTerminalStore((s) => s.chartPlan);
  const drafting = active === "draft";
  const [draft, setDraft] = useState(() => seed ? roundedTacticalDraft(seed)
    : drafting ? buildDraftTactical(bars, livePrice, pool) : null);
  const [drag, setDrag] = useState<{ id: string; price: number } | null>(null);
  const updateDrag = useCallback((id: string, price: number | null) => {
    setDrag(price === null ? null : { id, price });
  }, []);
  const setActive = useTerminalStore((s) => s.setChartPlan);
  const monitors = useTerminalStore((s) => s.monitorRules);
  const [showFills, setShowFills] = useState(true);
  const [showPlan, setShowPlan] = useState(true);
  const [scene, setScene] = useState<Scene>(empty);
  const [activeDay, setActiveDay] = useState("");
  const [pendingLocate, setPendingLocate] = useState<{ owner: string; symbol: string; day: string; reqSeq: number } | null>(null);
  const locateSeqRef = useRef(0);
  const [editing, setEditing] = useState<{ plan?: Plan; draft: Terms; change?: string } | null>(null);
  const [price, setPrice] = useState<PricePick | null>(null);
  const expected = useTerminalStore((s) => s.chartAlertVersion);
  const visible = draft ? { source: "draft" as const, sourceLabel: seed?.sourceLabel || "落子推演", levels: draft }
    : !drafting && showPlan ? source : undefined;
  const base = visible?.levels;
  const spec: TacticalSpec | null = visible && base ? {
    ...visible, livePrice, levels: { ...(drag ? applyDragToLevels(base, drag.id, drag.price) : base), cost },
  } : null;
  const metrics = spec && computeTacticalMetrics(spec);
  const project = (price: number) => candle.current?.priceToCoordinate(price) ?? null;
  const groups = useMemo(
    () => fillGroups(owner && showFills ? (journal.data?.fills ?? []) : [], symbol),
    [owner, showFills, journal.data, symbol]
  );
  const validDays = useMemo(() => new Set(bars.map((b) => b.iso)), [bars]);
  const journalPending = journal.isPending || (journal.data === undefined && !journal.isError);
  const activeFills = activeDay && validDays.has(activeDay) ? (groups.get(activeDay) ?? []) : [];
  const fillsDialogOpen = Boolean(journal.data && showFills && activeDay && activeFills.length > 0);
  useEffect(() => {
    if (!pendingLocate) return;
    if (pendingLocate.owner !== (owner ?? "") || pendingLocate.symbol !== symbol || !showFills || !active) {
      setPendingLocate(null);
      return;
    }
    if (journalPending) return;
    const targetDay = pendingLocate.day;
    setPendingLocate(null);
    if (!journal.isError && journal.data && validDays.has(targetDay) && (groups.get(targetDay)?.length ?? 0) > 0) {
      setActiveDay(targetDay);
    }
  }, [pendingLocate, owner, symbol, showFills, active, journalPending, journal.isError, journal.data, validDays, groups]);
  useEffect(() => {
    if (activeDay && !fillsDialogOpen) setActiveDay("");
  }, [activeDay, fillsDialogOpen]);
  const rules = useMemo(
    () =>
      monitors.filter(
        (rule) =>
          rule.symbol === symbol &&
          !rule.plan_link &&
          ["PRICE_ABOVE", "PRICE_BELOW", "STOP_LOSS"].includes(rule.rule_type)
      ),
    [monitors, symbol]
  );
  const [alertId, setAlertId] = useState(expected !== null ? "" : "first");
  const selectedRule =
    !owner || drafting || !active ? undefined : alertId === "first"
      ? rules.find((r) => r.enabled && !r.over_limit_paused)
      : rules.find((r) => r.rule_id === alertId);

  const lines = useMemo(() => {
    const list: Line[] = [];
    if (base)
      for (const level of levels) {
        if (level === "low" && base.low === base.high) continue;
        const price = base[level];
        if (!positivePrice(price)) continue;
        list.push({
          id: level,
          level,
          price,
          label: level === "high" && base.low === price ? "入场价" : levelLabel[level],
          tone: level === "stop" ? "text-down" : level === "target" ? "text-up" : "text-gold",
        });
      }
    if (selectedRule && positivePrice(selectedRule.threshold))
      list.push({
        id: selectedRule.rule_id,
        price: selectedRule.threshold,
        rule: selectedRule,
        tone: "text-optic",
        label:
          !selectedRule.enabled || selectedRule.over_limit_paused
            ? "暂停"
            : selectedRule.rule_type === "PRICE_ABOVE"
              ? "上穿提醒"
              : selectedRule.rule_type === "STOP_LOSS"
                ? "止损提醒"
                : "下探提醒",
      });
    return list;
  }, [base, selectedRule]);

  const draw = useCallback(() => {
    const series = candle.current,
      terminal = chart.current,
      node = host.current;
    if (!series || !terminal || !node) return;
    const axis = terminal.timeScale();
    const width = Math.max(0, axis.width());
    const height = Math.max(0, (node.clientHeight - axis.height()) * 0.73);
    if (!Number.isFinite(width) || !Number.isFinite(height)) return;
    const prices: Scene["prices"] = {};
    const marks: Scene["marks"] = [];
    for (const line of lines) {
      const y = series.priceToCoordinate(line.price);
      if (y != null && Number.isFinite(y)) prices[line.id] = y;
    }
    for (const bar of bars) {
      const day = bar.iso;
      if (!groups.has(day)) continue;
      const x = axis.timeToCoordinate(day as Time);
      const y = series.priceToCoordinate(bar.h);
      if (x == null || y == null || !Number.isFinite(x) || !Number.isFinite(y) || x < 8 || x > width - 8) continue;
      marks.push({ day, x, y: Math.max(13, Math.min(height - 12, y - 14)) });
    }
    setScene({ prices, width, height, marks });
  }, [bars, candle, chart, groups, host, lines]);

  useEffect(() => {
    refresh.current = draw;
    const frame = window.requestAnimationFrame(draw);
    return () => {
      refresh.current = null;
      window.cancelAnimationFrame(frame);
    };
  }, [refresh, draw, livePrice]);

  useEffect(() => {
    if (!active?.startsWith("fill:") || !bars.length) return;
    const [, day, stock] = active.split(":");
    const frame = requestAnimationFrame(() => {
      if (useTerminalStore.getState().chartPlan !== active) return;
      setActive("recent");
      if (stock !== symbol) return;
      const index = bars.findIndex((b) => b.iso === day);
      if (index < 0) {
        useTerminalStore.getState().pushToast({ title: day + " 缺少日线，无法定位成交标记", tone: "info" });
        return;
      }
      chart.current
        ?.timeScale()
        .setVisibleLogicalRange({ from: index - 32, to: Math.min(index + 16, bars.length + 4) });
      setPendingLocate({ owner: owner ?? "", symbol, day, reqSeq: ++locateSeqRef.current });
    });
    return () => cancelAnimationFrame(frame);
  }, [active, bars, chart, owner, setActive, symbol]);

  // Shift only the draggable labels, never the actual price lines.
  const inset = Math.min(legendInset, Math.max(0, scene.height - lines.length * 23));
  const positions = spreadLabels(
    Object.entries(scene.prices).map(([id, y]) => ({ id, y: y - inset })),
    scene.height - inset
  );
  function preview(line: Line, next: number) {
    if (line.rule) {
      setPrice({
        owner,
        price: next,
        name: line.rule.name,
        symbol,
        mode: line.rule.rule_type === "STOP_LOSS" ? "stop" : "trig",
        rule: line.rule,
      });
    } else if (draft && line.level) {
      setDraft(applyDragToLevels(draft, line.level, next));
    } else if (chosen && source?.planId === chosen.id && line.level) {
      let draft = amendLevel(proposal(symbol, chosen), line.level, next);
      if (line.level === "high" && chosen.low === chosen.high) draft = amendLevel(draft, "low", next);
      const change = next !== line.price ? line.label + " " + line.price + " → " + next : undefined;
      setEditing({ plan: chosen, draft, change });
    } else if (pool && source?.source === "pool" && line.level) {
      const initial = buildDraftTactical(bars, livePrice, pool);
      if (initial) setEditing({ draft: draftToPlanTerms(symbol, applyDragToLevels(initial, line.level, next)) });
    }
  }
  function saveDraft() {
    if (!owner) return useTerminalStore.getState().openGuestAuthGate("登录后可将推演保存为个人计划");
    if (draft) setEditing({ draft: draftToPlanTerms(symbol, draft) });
  }
  return (
    <>
      <div
        className={styles.plot}
        style={{ width: scene.width, height: scene.height }}
      >
        {scene.height > 40 && spec && metrics && (
          <>
            <TacticalBandsOverlay levels={spec.levels} metrics={metrics} project={project} height={scene.height} />
            <TacticalCaliperHud
              spec={spec}
              metrics={metrics}
              {...alerts}
              onSave={saveDraft}
              onReset={() => {
                useTerminalStore.getState().clearTacticalSeed();
                setDraft(buildDraftTactical(bars, livePrice, pool));
              }}
              onQuickFill={() => useTerminalStore.getState().setQuickFillOpen(true)}
              onDismiss={dismissTactical}
            />
          </>
        )}
        {scene.height > 40 &&
          scene.marks.map(({ day, x, y }) => {
            const fills = groups.get(day) ?? [];
            const label = fills.every((f) => f.side === "buy")
              ? "买"
              : fills.every((f) => f.side === "sell")
                ? "卖"
                : "双";
            return (
              <button
                className={
                  "pointer-events-auto absolute grid h-5 w-5 -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full bg-panel text-[10px] font-semibold shadow ring-1 ring-current hover:z-10 " +
                  (label === "买" ? "text-up" : label === "卖" ? "text-down" : "text-gold")
                }
                style={{ left: x, top: y }}
                key={day}
                title={day + " 真实记录 " + fills.length + " 笔"}
                aria-label={day + " 查看真实成交"}
                onClick={() => setActiveDay(day)}
              >
                {label}
              </button>
            );
          })}
        {scene.height > 40 &&
          lines.map(
            (line) =>
              scene.prices[line.id] != null && (
                <ChartLevel
                  key={(drafting ? "draft" : chosen?.version ?? "") + line.id + line.price}
                  line={line}
                  y={scene.prices[line.id]}
                  labelY={positions[line.id] + inset}
                  project={project}
                  onDragChange={line.level ? updateDrag : undefined}
                  toPrice={(y) => candle.current?.coordinateToPrice(y) ?? null}
                  layerHeight={scene.height}
                  preview={preview}
                />
              )
          )}
        {owner && active && !drafting && (
          <div className="pointer-events-auto absolute left-1.5 top-full mt-1 flex max-w-[calc(100%-8px)] items-center gap-1 overflow-x-auto whitespace-nowrap rounded-xl bg-panel/95 p-1 text-[11px] text-ink2 shadow-md">
            <button
              className="desk-button !h-6 !px-1.5"
              title="隐藏交易标记"
              aria-label="隐藏交易标记"
              onClick={dismissTactical}
            >
              <X size={14} />
            </button>
            {plans.isError ? (
              <button onClick={() => void plans.refetch()}>重试读取计划</button>
            ) : plans.isPending ? (
              <span>正在核对计划…</span>
            ) : expired ? (
              <>
                <span className="px-1 text-gold">{linked ? "提醒后预案已有修改" : "原预案已不在跟踪列表"}</span>
                {linked ? (
                  <button className="desk-button !h-6 !text-optic" onClick={() => setActive(linked.id)}>
                    查看当前版
                  </button>
                ) : (
                  <Link className="desk-button !h-6 !text-optic" href="/trade?tab=plans">
                    查看计划
                  </Link>
                )}
              </>
            ) : chosen ? (
              <>
                <PrecisionSelect
                  className="max-w-32"
                  value={showPlan ? chosen.id : ""}
                  aria-label="图上计划"
                  options={[
                    ["", "隐藏计划"],
                    ...candidates.map((p) => [p.id, p.source + " · " + p.goal.slice(0, 30)] as const),
                  ]}
                  onChange={(id) => {
                    setShowPlan(!!id);
                    if (id) setActive(id);
                  }}
                />
                <PlanButton plan={chosen} className="desk-button !h-6 !px-1.5 !text-optic">
                  {chosen.book ? "修改" : "转为预案"}
                </PlanButton>
                {chosen.book && (
                  <PlanButton plan={chosen} intent="check" className="desk-button !h-6 !px-1.5">
                    核验
                  </PlanButton>
                )}
                {showPlan && (
                  <Link className="desk-button !h-6 !px-1.5 !text-optic" href={recordPlanHref(chosen)}>
                    关联记账
                  </Link>
                )}
              </>
            ) : (
              <PlanButton symbol={symbol} className="desk-button !h-6 !px-1.5 !text-optic">
                制定预案
              </PlanButton>
            )}
            {rules.length > 0 && (
              <PrecisionSelect
                className="max-w-32"
                aria-label="图上价格提醒"
                value={selectedRule?.rule_id ?? ""}
                options={[
                  ["", "隐藏提醒"],
                  ...rules.map((r) => [r.rule_id, r.rule_label + " · " + r.threshold] as const),
                ]}
                onChange={setAlertId}
              />
            )}
            {journal.isError && showFills ? (
              <button onClick={() => void journal.refetch()}>重试读取成交</button>
            ) : (
              <button
                className="desk-button !h-6 !px-1.5"
                aria-pressed={showFills}
                title="仅显示图中日期的真实记录"
                onClick={() => setShowFills(!showFills)}
              >
                真实成交{showFills && !journal.isPending ? " " + scene.marks.length + " 天" : ""}
              </button>
            )}
          </div>
        )}
      </div>
      {price && <ChartPriceDialog pick={price} close={() => setPrice(null)} />}
      {editing && owner && (
        <Dialog.Root
          open
          onOpenChange={(o) => {
            if (!o) setEditing(null);
          }}
        >
          <PlanDialog
            symbol={symbol}
            plan={editing.plan}
            initial={editing.draft}
            changeLabel={editing.change}
            preview={!!editing.change && !planError(editing.draft)}
            close={() => setEditing(null)}
          />
        </Dialog.Root>
      )}
      {journal.data && (
        <FillsDialog
          open={fillsDialogOpen}
          day={fillsDialogOpen ? activeDay : ""}
          fills={fillsDialogOpen ? activeFills : []}
          close={() => {
            setPendingLocate(null);
            setActiveDay("");
          }}
        />
      )}
    </>
  );
}
