"use client";

import type { ApiMarketRegime } from "@pgc-ai/api-contract";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, ChevronDown, X } from "lucide-react";
import { useSheetField } from "@/hooks/useSheetField";
import type { IntradayMarketObservation } from "@/types/screener";
import { api } from "@/lib/api";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface Props {
  day: string;
  regime?: ApiMarketRegime | null;
  stage: string;
  score?: number | null;
  cap?: number | null;
  observation?: IntradayMarketObservation | null;
  source?: "archive" | "live" | "close";
  applied?: { label: string; regime: string; total: number; single: number; allow: boolean };
}

function measure(value?: number | null, units = "") {
  return value != null && Number.isFinite(value) ? String(value) + units : "—";
}

function CycleDetail({ day, stage, score, cap, regime, source = "close", observation, applied }: Props) {
  const { data, isPending, refetch } = useQuery({
    queryKey: ["review", "cycle", day],
    queryFn: () => api.hotmoneyReview(day),
    enabled: !!day && source !== "live",
    retry: false,
    staleTime: 60_000,
  });
  const header = data?.trade_date === day ? data.emotion_header : null;
  const metrics = source === "live" ? observation : header?.pulse_metrics;
  const dates = useTerminalStore((s) => s.rollingDays);
  const index = dates.findIndex((d) => d.iso === day);
  const [, setOverride] = useSheetField<string | null>("review/override/" + day, null);
  const [, setTab] = useSheetField("review/overview", "overview");
  const review = () => {
    if (index < 0) return;
    const s = useTerminalStore.getState();
    setOverride(null);
    setTab("overview");
    s.setDayIdx(index);
    s.setActiveView("review");
  };
  const different =
    source !== "live" && header && (header.stage_label !== stage || header.temperature !== score);
  return (
    <div className="space-y-4 text-xs leading-relaxed text-ink2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Dialog.Title className="text-base font-bold text-ink1">情绪依据</Dialog.Title>
        <time className="font-mono-num ml-auto">{day}</time>
        <Dialog.Close
          aria-label="关闭情绪依据"
          className="grid size-8 place-items-center rounded-full hover:bg-subtle"
        >
          <X size={17} />
        </Dialog.Close>
      </div>
      <Dialog.Description className="flex flex-wrap items-baseline gap-x-2">
        <b className="text-2xl text-ink1">{stage}</b>
        {score != null && <strong className="font-mono-num text-2xl text-gold">{measure(score, "°")}</strong>}
        {{ archive: "当日选股留档", live: "盘中估算", close: "收盘记录" }[source]}
      </Dialog.Description>
      {source === "live" && !metrics ? (
        <p>仅收到部分盘中记录，收盘后请对照当日复盘。</p>
      ) : source !== "live" && isPending && day ? (
        <p role="status">正在核对当日数据…</p>
      ) : !metrics ? (
        <p role="status">
          暂时读不到同日复盘。
          {day && (
            <button onClick={() => void refetch()} className="text-optic">
              重试
            </button>
          )}
        </p>
      ) : (
        <div className="space-y-3">
          {different && (
            <p className="text-gold">
              当前复盘记录为 {header.stage_label} {measure(header.temperature, "°")}
              。下方按最新复盘资料列示，保留原记录供比对。
            </p>
          )}
          <dl className="grid grid-cols-3 gap-x-2 gap-y-3 rounded-subtle bg-rail p-4">
            {(
              [
                ["上涨", metrics.up_count, "家"],
                ["下跌", metrics.down_count, "家"],
                ["红盘占比", metrics.red_ratio_pct, "%"],
                ["涨停", metrics.zt_count, "家"],
                ["跌停", metrics.dt_count, "家"],
                ["炸板率", metrics.break_rate_pct, "%"],
              ] as const
            ).map(([name, value, suffix]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd className="font-mono-num mt-1 text-sm font-semibold text-ink1">
                  {measure(value, suffix)}
                </dd>
              </div>
            ))}
          </dl>
          <p>{metrics.coverage_note}</p>
          <p>按涨跌家数、涨跌停家数和可用的连板、炸板、回撤数据判断短线情绪。缺少关键样本时暂停判断。</p>
        </div>
      )}
      {regime?.regime_label && (
        <div className="space-y-1 rounded-subtle bg-rail p-3">
          <strong className="text-ink1">{[regime.regime_label, regime.size_style_label, regime.emotion_zone_label].filter(Boolean).join(" · ")}</strong>
          <p className="font-mono-num tabular-nums">
            {regime.gross_cap != null && Number.isFinite(regime.gross_cap) && `组合建议总仓 ${Math.round(100 * regime.gross_cap)}%`}
            {regime.emotion_percentile != null && Number.isFinite(regime.emotion_percentile) &&
              ` · 情绪强于近60日约 ${Math.round(100 * regime.emotion_percentile)}% 的交易日`}
          </p>
        </div>
      )}
      {cap != null && (
        <p>
          短线情绪参考上限 <b className="font-mono-num text-ink1">{measure(cap, "%")}</b>
          。这项参考只反映市场阶段，不代表个人持仓。
        </p>
      )}
      {applied && (
        <div className="space-y-1.5 rounded-xl bg-optic/10 p-3">
          <div className="font-medium text-ink1">
            研究规则 · {applied.label} · {applied.regime}
          </div>
          <p>
            结合指数环境和个人设置，研究规则限制总仓为 {measure(applied.total, "%")}，单只{" "}
            {measure(applied.single, "%")}。{!applied.allow && "本轮暂停新增仓位建议。"}
          </p>
        </div>
      )}
      {index >= 0 && source !== "live" && (
        <Dialog.Close asChild>
          <button
            onClick={review}
            className="inline-flex h-9 w-full items-center justify-center gap-1 rounded-xl bg-optic/15 text-sm font-semibold text-optic hover:bg-optic/20"
          >
            查看当日复盘 <ArrowUpRight size={16} />
          </button>
        </Dialog.Close>
      )}
    </div>
  );
}

export function MarketCycleReading(props: Props) {
  return (
    <Dialog.Root>
      <Dialog.Trigger
        className="inline-flex min-h-8 shrink-0 items-center gap-1.5 rounded-lg px-2 text-xs font-semibold text-ink1 hover:bg-subtle"
        title="查看市场情绪与仓位参考依据"
      >
        <span className="sr-only">情绪依据</span>
        {props.stage}
        {props.score != null && <span className="font-mono-num text-gold">{measure(props.score, "°")}</span>}
        <ChevronDown size={13} className="text-ink2" />
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/55 backdrop-blur-[2px]" />
        <Dialog.Content className="fixed inset-x-0 bottom-0 z-[121] mx-auto max-h-[90dvh] w-full max-w-md overflow-y-auto rounded-t-card bg-panel p-5 pb-[max(20px,env(safe-area-inset-bottom))] shadow-2xl outline-none sm:bottom-auto sm:top-1/2 sm:-translate-y-1/2 sm:rounded-card">
          <CycleDetail {...props} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
