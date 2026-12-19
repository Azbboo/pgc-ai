"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import Link from "next/link";
import { replayHref } from "@/components/replay/model";

import * as Dialog from "@radix-ui/react-dialog";
import { CircleHelp, ListFilter, History, X } from "lucide-react";
import { MarketCycleReading } from "@/components/shared/MarketCycleReading";
import type { StrategyArenaPayload, StrategyArenaSelectionId } from "@/types/terminal";
import type { CandidateEvaluation, CandidateScope, CandidateSet } from "./candidateSelection";

const SCENES: Partial<Record<StrategyArenaSelectionId, string>> = {
  opportunities: "全部机会",
  resonance: "多策略共振",
  sector_resonance_trend: "主线核心",
  auction_hunter: "竞价抢筹",
  r08_weak_to_strong: "弱转强",
  vol_breakout: "放量突破",
  first_board: "首板启动",
  first_board_pullback: "首板回调",
  chan_structure_buy: "缠论中枢二三买",
  breakout_pullback_vcp: "真突破缩量回踩",
  trend_core_dip_v2: "趋势回调",
  hotmoney_resonance: "活跃资金",
};

const scopes = [
  ["all", "原始结果"],
  ["focus", "重点研究"],
  ["core", "核心跟踪"],
] as const;

type ScopeBarProps = {
  historical: boolean;
  displayed: CandidateSet["all"];
  arena: StrategyArenaPayload;
  selection: CandidateSet;
  scope: CandidateScope;
  onChange: (scope: CandidateScope) => void;
  onScene: (id: StrategyArenaSelectionId) => void;
};

export function CandidateScopeBar({
  arena,
  selection,
  historical,
  displayed,
  scope,
  onChange,
  onScene,
}: ScopeBarProps) {
  const current = arena.selected_strategy;
  return (
    <section
      aria-label="按场景精选"
      className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 px-3 pb-1 pt-2 text-xs"
    >
      <label className="relative flex shrink-0 items-center gap-1">
        <ListFilter aria-hidden className="pointer-events-none absolute left-2 text-optic" size={15} />
        <PrecisionSelect<StrategyArenaSelectionId>
          aria-label="切换选股场景"
          value={current.strategy_id}
          onChange={onScene}
          size="md"
          className="max-w-[38vw] !pl-7 font-semibold md:max-w-40"
          options={[
            ["opportunities", "全部机会"],
            ["resonance", "多策略共振"],
            ...arena.strategies.map((item) => [item.strategy_id, SCENES[item.strategy_id] ?? item.short_name] as const),
          ]}
        />
      </label>
      <div className="shrink-0">
        <MarketCycleReading
          day={arena.trade_date}
          stage={arena.stage_verified === false ? "阶段待核" : arena.emotion.stage_label}
          score={arena.stage_verified === false ? null : arena.emotion.temp}
          cap={arena.stage_verified === false ? null : arena.emotion.position_cap_pct}
          observation={arena.live_status?.observation}
          source={arena.live_status?.observation ? "live" : arena.basis === "archived" ? "archive" : "close"}
        />
      </div>
      <div
        role="group"
        aria-label="候选范围"
        className="order-3 flex min-w-0 max-w-full items-center gap-0.5 rounded-[5px] bg-rail p-0.5 max-md:flex-1 max-md:basis-[calc(100%-46px)] md:order-none"
      >
        {scopes.map(([id, name]) => (
          <button
            key={id}
            type="button"
            onClick={() => onChange(id)}
            aria-pressed={id === scope}
            className={`flex h-8 flex-1 items-center justify-center whitespace-nowrap rounded-[10px] px-1 text-[11px] transition-colors sm:px-2 sm:text-xs focus-visible:outline-optic ${
              id === scope ? "bg-optic/15 font-semibold text-optic" : "text-ink2 hover:text-ink1"
            }`}
          >
            {name}
            <span className="font-mono-num tabular-nums ml-1">{selection[id].length}</span>
          </button>
        ))}
      </div>
      <div className="order-4 flex shrink-0 items-center gap-1 md:order-none">
        <Dialog.Root>
          <Dialog.Trigger className="desk-button" aria-label="精选依据" title="查看精选依据">
            <CircleHelp size={15} />
            <span className="hidden sm:inline">精选依据</span>
          </Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/55 backdrop-blur-[2px]" />
            <Dialog.Content className="fixed inset-x-0 bottom-0 z-[121] mx-auto max-h-[88dvh] max-w-md space-y-4 overflow-auto rounded-t-3xl bg-panel p-5 pb-[max(20px,env(safe-area-inset-bottom))] text-sm leading-relaxed text-ink2 shadow-2xl outline-none sm:bottom-auto sm:top-1/2 sm:-translate-y-1/2 sm:rounded-3xl">
              <div className="flex items-center justify-between">
                <Dialog.Title className="text-base font-bold text-ink1">精选依据</Dialog.Title>
                <Dialog.Close aria-label="关闭精选依据" className="desk-button">
                  <X size={17} />
                </Dialog.Close>
              </div>
              <Dialog.Description className="rounded-[var(--desk-round)] bg-optic/10 p-3 font-medium text-optic">
                重点至多 20 只 · 核心至多 5 只 · 同源只计一次
              </Dialog.Description>
              <p>
                只看当前场景返回的结果。量价、个股资金、板块扩散、市场环境各计一组。命中多套策略不会重复加分。
              </p>
              <p>
                当日上涨，或五日线高于十日线且现价守住十日线，计一组量价证据。当前市场阶段符合该策略偏好时，计一组环境证据。
              </p>
              <p>
                重点至少两组，其中要有资金净流入或板块至少两只涨停。核心至少三组。同一行业重点最多四只，核心最多两只。
              </p>
              <p>
                优先看证据组数，再看跟踪降权后的策略分和原始排名。行情缺失、风险未解除或仅供观察的标的只保留在原始结果。展开明细行查看具体原因。
              </p>
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      </div>
      {displayed.length > 1 && (
        <Link
          className="desk-button replay-entry ml-auto max-md:order-1"
          href={
            replayHref(
              displayed.slice(0, 9).map((item) => item.symbol),
              arena.trade_date,
              displayed[0].symbol,
              1
            ) + (historical ? "&cutoff=1" : "")
          }
        >
          <History size={14} className="max-[365px]:hidden" />
          回放{displayed.length > 9 ? "前 9 只" : "候选"}
        </Link>
      )}
    </section>
  );
}

export function CandidateEvidence({ evaluation }: { evaluation: CandidateEvaluation }) {
  const { hits, groups, level, reason } = evaluation;
  const label = level === "core" ? "核心" : level === "focus" ? "重点" : "原始";
  return (
    <details className="mt-1 text-xs leading-relaxed">
      <summary className="cursor-pointer text-[11.5px] text-ink2 hover:text-ink1">
        <span className={level === "all" ? "text-ink2" : "font-medium text-optic"}>{label}</span>
        <span className="font-mono-num tabular-nums">
          {" "}
          · 命中 {hits} 套 · {evaluation.count} 组证据
        </span>
        {evaluation.adjustment && <span className="ml-1.5 text-gold">{evaluation.adjustment}</span>}
        {evaluation.preference && <span className="ml-1.5 text-optic">{evaluation.preference}</span>}
        {reason && <span className="ml-1.5 text-ink2">{reason}</span>}
      </summary>
      <dl className="mt-2 space-y-1.5 rounded-[5px] bg-rail p-3">
        {groups.map((group) => (
          <div key={group.name} className="flex items-baseline gap-2">
            <dt className={`shrink-0 ${group.supports ? "text-optic" : "text-ink2"}`}>
              {group.name} · {group.supports ? "符合" : "待核"}
            </dt>
            <dd className="font-mono-num tabular-nums text-ink2">{group.detail}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

export function NoQualifiedCandidates({
  arena,
  selection,
  scope,
  triggeredToday,
  onReset,
  onScene,
}: {
  arena: StrategyArenaPayload;
  onScene: (id: StrategyArenaSelectionId) => void;
  selection: CandidateSet;
  scope: CandidateScope;
  triggeredToday?: number;
  onReset: () => void;
}) {
  if (!selection.all.length) {
    const alternatives = arena.sector_scope
      ? []
      : arena.strategies
          .filter(
            (item) =>
              item.strategy_id !== arena.selected_strategy.strategy_id &&
              !item.is_observation_demoted &&
              !item.stage_blocked &&
              (item.today_hit_count ?? 0) > 0
          )
          .sort((a, b) => (b.today_hit_count ?? 0) - (a.today_hit_count ?? 0))
          .slice(0, 3);
    return (
      <div className="grid min-h-48 place-content-center justify-items-center gap-2 px-4 text-center text-xs text-ink2">
        <strong className="text-sm text-ink1">
          {triggeredToday ? (
            <>当前暂无入选，今日曾触发 <span className="font-mono-num tabular-nums">{triggeredToday}</span> 只</>
          ) : "当前场景暂无结果"}
        </strong>
        <p>
          {triggeredToday ? "展开下方列表，查看已退出和触发后封板的标的。" : alternatives.length
            ? "可切换场景查看其他策略的原始命中，精选条件保持不变。"
            : "请切换场景或刷新，当前没有可供精选的标的。"}
        </p>
        <div className="mt-1 flex flex-wrap justify-center gap-2">
          {alternatives.map((item) => (
            <button
              type="button"
              key={item.strategy_id}
              onClick={() => onScene(item.strategy_id)}
              className="rounded-md border border-hairline px-3 py-1.5 text-optic hover:bg-subtle"
            >
              {SCENES[item.strategy_id] ?? item.short_name}
              <span className="font-mono-num tabular-nums ml-1">{item.today_hit_count}</span>
            </button>
          ))}
        </div>
      </div>
    );
  }
  const reasons = new Map<string, number>();
  for (const evaluation of selection.evaluations.values()) {
    if (!evaluation.reason) continue;
    reasons.set(evaluation.reason, (reasons.get(evaluation.reason) ?? 0) + 1);
  }
  const top = [...reasons].sort((a, b) => b[1] - a[1]).slice(0, 3);
  return (
    <div className="grid min-h-44 place-content-center justify-items-center gap-2 px-4 text-center text-xs text-ink2">
      <strong className="text-sm text-ink1">
        当前场景暂无符合{scope === "core" ? "核心跟踪" : "重点研究"}条件的标的
      </strong>
      <span className="font-mono-num tabular-nums">{top.map(([reason, n]) => `${reason} ${n} 只`).join(" · ")}</span>
      <button
        type="button"
        className="mt-1 rounded-md border border-hairline px-3 py-1.5 text-optic hover:bg-subtle"
        onClick={onReset}
      >
        查看原始结果和未入选原因
      </button>
    </div>
  );
}
