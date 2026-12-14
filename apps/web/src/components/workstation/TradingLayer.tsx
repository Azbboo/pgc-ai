"use client";

import { useCallback, useEffect, useMemo, useState, type RefObject } from "react";
import Link from "next/link";
import * as Dialog from "@/components/shared/ControlledDialog";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import type { IChartApi, ISeriesApi, Time } from "lightweight-charts";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { request } from "@/lib/httpClient";
import { fmtPrice } from "@/lib/formatters";
import type { LiveTick, UniversalKlineBar } from "@/types/terminal";
import { recordPlanHref, type Fill, type Journal, type Plan } from "@/components/trade/journal";
import { usePlans } from "@/components/trade/usePlans";
import { PlanButton, PlanDialog } from "@/components/trade/PlanDialog";
import { levelLabel, levels, planError, proposal, type Terms } from "@/components/trade/planModel";
import { ChartPriceDialog, type PricePick } from "./ChartPriceDialog";
import { ChartLevel, type Line } from "./ChartLevel";
import { amendLevel, fillGroups, selectChartPlan, spreadLabels } from "./chartPlanModel";

type Props = {
  candle: RefObject<ISeriesApi<"Candlestick"> | null>;
  chart: RefObject<IChartApi | null>;
  refresh: RefObject<(() => void) | null>;
  host: RefObject<HTMLDivElement | null>;
  symbol: string;
  bars: UniversalKlineBar[];
  tick?: LiveTick;
};
type Scene = {
  width: number;
  height: number;
  prices: Record<string, number>;
  marks: { x: number; day: string; y: number }[];
};
const empty: Scene = { width: 0, height: 0, prices: {}, marks: [] };

export function TradingLayer(props: Props) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const visible = useTerminalStore((s) => !s.privacyMode && s.activeSymbol === props.symbol && !!s.chartPlan);
  if (!visible || !owner || !token) return null;
  return <Records key={owner} {...props} owner={owner} token={token} />;
}

function Records({
  candle,
  chart,
  host,
  refresh,
  symbol,
  bars,
  tick,
  owner,
  token,
}: Props & { owner: string; token: string }) {
  const active = useTerminalStore((s) => s.chartPlan);
  const setActive = useTerminalStore((s) => s.setChartPlan);
  const monitors = useTerminalStore((s) => s.monitorRules);
  const [showFills, setShowFills] = useState(true);
  const [showPlan, setShowPlan] = useState(true);
  const [scene, setScene] = useState<Scene>(empty);
  const [activeDay, setActiveDay] = useState("");
  const [editing, setEditing] = useState<{ plan: Plan; draft: Terms; change?: string } | null>(null);
  const [price, setPrice] = useState<PricePick | null>(null);
  const plans = usePlans();
  const journal = useQuery({
    queryKey: ["trade-journal", owner, "actual"],
    enabled: showFills,
    queryFn: ({ signal }) => request<Journal>("/user/trades?account=actual", { token, signal }),
    staleTime: 15_000,
    retry: false,
    gcTime: 0,
  });
  const expected = useTerminalStore((s) => s.chartAlertVersion);
  const linked = selectChartPlan(plans.data ?? [], symbol, active, expected !== null);
  const expired = expected !== null && (!linked || linked.version !== expected);
  const chosen = expired ? undefined : linked;
  const candidates = plans.data?.filter((p) => p.symbol === symbol) ?? [];
  const groups = useMemo(
    () => fillGroups(showFills ? (journal.data?.fills ?? []) : [], symbol),
    [showFills, journal.data, symbol]
  );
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
    alertId === "first"
      ? rules.find((r) => r.enabled && !r.over_limit_paused)
      : rules.find((r) => r.rule_id === alertId);

  const lines = useMemo(() => {
    const list: Line[] = [];
    if (chosen && showPlan)
      for (const level of levels) {
        const price = chosen[level];
        if (price == null || !Number.isFinite(price) || price <= 0) continue;
        list.push({
          id: level,
          level,
          price,
          label: levelLabel[level],
          tone: level === "stop" ? "text-down" : level === "target" ? "text-up" : "text-gold",
        });
      }
    if (selectedRule)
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
  }, [chosen, showPlan, selectedRule]);

  const draw = useCallback(() => {
    const series = candle.current,
      terminal = chart.current,
      node = host.current;
    if (!series || !terminal || !node) return;
    const axis = terminal.timeScale();
    const width = Math.max(0, axis.width());
    const height = Math.max(0, (node.clientHeight - axis.height()) * 0.73);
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
      if (x == null || y == null || x < 8 || x > width - 8) continue;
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
  }, [refresh, draw, tick]);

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
      setActiveDay(day);
    });
    return () => cancelAnimationFrame(frame);
  }, [active, bars, chart, setActive, symbol]);

  const positions = spreadLabels(
    Object.entries(scene.prices).map(([id, y]) => ({ id, y })),
    scene.height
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
    } else if (chosen && line.level) {
      const draft = amendLevel(proposal(symbol, chosen), line.level, next);
      const change = next !== line.price ? line.label + " " + line.price + " → " + next : undefined;
      setEditing({ plan: chosen, draft, change });
    }
  }
  const selectStyle = "min-w-0 max-w-32 truncate rounded-md bg-subtle p-1 text-ink1";
  return (
    <>
      <div
        className="pointer-events-none absolute left-0 top-0 z-[13]"
        style={{ width: scene.width, height: scene.height }}
      >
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
                  key={(chosen?.version ?? "") + line.id + line.price}
                  line={line}
                  y={scene.prices[line.id]}
                  labelY={positions[line.id]}
                  project={(p) => candle.current?.priceToCoordinate(p) ?? null}
                  toPrice={(y) => candle.current?.coordinateToPrice(y) ?? null}
                  layerHeight={scene.height}
                  preview={preview}
                />
              )
          )}
        <div className="pointer-events-auto absolute left-1.5 top-full mt-1 flex max-w-[calc(100%-8px)] items-center gap-1 overflow-x-auto whitespace-nowrap rounded-xl bg-panel/95 p-1 text-[11px] text-ink2 shadow-md">
          <button
            className="desk-button !h-6 !px-1.5"
            title="隐藏交易标记"
            aria-label="隐藏交易标记"
            onClick={() => setActive(null)}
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
              <select
                className={selectStyle}
                value={showPlan ? chosen.id : ""}
                aria-label="图上计划"
                onChange={(e) => {
                  setShowPlan(!!e.target.value);
                  if (e.target.value) setActive(e.target.value);
                }}
              >
                <option value="">隐藏计划</option>
                {candidates.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.source} · {p.goal.slice(0, 30)}
                  </option>
                ))}
              </select>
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
            <select
              className={selectStyle}
              aria-label="图上价格提醒"
              value={selectedRule?.rule_id ?? ""}
              onChange={(e) => setAlertId(e.target.value)}
            >
              <option value="">隐藏提醒</option>
              {rules.map((r) => (
                <option key={r.rule_id} value={r.rule_id}>
                  {r.rule_label} · {r.threshold}
                </option>
              ))}
            </select>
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
      </div>
      {price && <ChartPriceDialog pick={price} close={() => setPrice(null)} />}
      {editing && (
        <Dialog.Root
          open
          onOpenChange={(o) => {
            if (!o) setEditing(null);
          }}
        >
          <PlanDialog
            plan={editing.plan}
            initial={editing.draft}
            changeLabel={editing.change}
            preview={!!editing.change && !planError(editing.draft)}
            close={() => setEditing(null)}
          />
        </Dialog.Root>
      )}
      {activeDay && journal.data && (
        <FillsDialog day={activeDay} fills={groups.get(activeDay) ?? []} close={() => setActiveDay("")} />
      )}
    </>
  );
}

function FillsDialog({ day, fills, close }: { day: string; fills: Fill[]; close: () => void }) {
  return (
    <Dialog.Root
      open
      onOpenChange={(o) => {
        if (!o) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/40" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[121] max-h-[85dvh] w-[min(390px,95vw)] -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-2xl bg-panel p-4 text-xs text-ink1 shadow-2xl">
          <Dialog.Title className="text-sm font-semibold">
            {fills[0]?.name} · {day}
          </Dialog.Title>
          <Dialog.Description className="my-2 text-ink2">
            真实记录 · 北京时间 · 共 {fills.length} 笔
          </Dialog.Description>
          {fills.map((f) => (
            <article key={f.seq} className="my-2 space-y-2 rounded-xl bg-subtle p-3">
              <p className="font-mono-num">
                {f.at.slice(11, 19)}　{f.side === "buy" ? "买入" : "卖出"}　{f.quantity} 股 ×{" "}
                {fmtPrice(f.price, 4)} 元
              </p>
              <p>费用　{f.fee == null ? "未记录" : fmtPrice(f.fee) + " 元"}</p>
              <p className="break-words">{f.reason || "未填写理由"}</p>
              {f.plan_snapshot && <p className="break-words text-ink2">当时的计划　{f.plan_snapshot.goal}</p>}
            </article>
          ))}
          <div className="flex justify-between">
            <Dialog.Close className="desk-button">回到图表</Dialog.Close>
            <Link
              className="desk-button !text-optic"
              href={
                "/trade?tab=fills" +
                (fills[0]?.book_id && fills[0].book_id !== "main" ? "&book=" + fills[0].book_id : "") +
                "#fill-" +
                (fills[0]?.seq ?? "")
              }
            >
              核对成交 →
            </Link>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
